"""Testing workflow: play-test, then up to MAX_ROUNDS of analyse → fix → re-test, then report.

playtest: a bot plays every level in Godot and measures what happened
analysis: the Testing agent reads the numbers and names problems, each tied to files
balance:  critical and major problems go back to the code agents that own those files;
          the result must still pass the Godot engine check (or that round is reverted)
retest:   the bot plays the changed game again
A round's changes are kept only if the re-test is better; a second round runs unless every level\nis finished with at most one death in total.
report:   before/after numbers, each round's analysis and changes, saved as a "test" document
"""

import asyncio
import logging
import uuid
from typing import Any

from app.agents.code import godot, project
from app.agents.code.agents import ScriptFile
from app.agents.code.pipeline import Programmer, programmers, repair, save_code, write_script
from app.agents.runtime import (
    run_sync,
    GameBrief,
    Outcome,
    combine,
    execute_run,
    latest_document,
    llm,
    save_document,
    tracked,
    update_task,
)
from app.agents.testing import agents as A
from app.models.project import ProjectStatus

logger = logging.getLogger(__name__)

MAX_ROUNDS = 2
FIX_SEVERITIES = ("critical", "major")


def _round_suffix(n: int) -> str:
    return "" if n == 1 else f"_{n}"


TASK_PLAN: list[tuple[str, str, str, str]] = [
    ("playtest", "Play-test every level", "Play-test bot", "playtest"),
    *[
        task
        for n in range(1, MAX_ROUNDS + 1)
        for task in (
            (f"analysis{_round_suffix(n)}", f"Analyse results (round {n})", "Testing Agent", "analysis"),
            (f"balance{_round_suffix(n)}", f"Apply fixes (round {n})", "Code Agents", "balance"),
            (f"retest{_round_suffix(n)}", f"Play-test again (round {n})", "Play-test bot", "retest"),
        )
    ],
    ("report", "Write test report", "Testing Agent", "report"),
]


def level_passed(report: dict[str, Any]) -> bool:
    return report.get("outcome") in ("exited", "won") and not report.get("objectives_incomplete")


def summarize(result: godot.PlaytestResult) -> dict[str, Any]:
    return {
        "ran": result.ran,
        "finished": result.finished,
        "levels": result.levels,
        "levels_passed": sum(level_passed(r) for r in result.levels),
        "deaths": sum(int(r.get("deaths", 0)) for r in result.levels),
        "errors": [e.render() for e in result.errors[:20]],
    }


def _all_good(result: godot.PlaytestResult, level_count: int) -> bool:
    summary = summarize(result)
    return summary["levels_passed"] == level_count and summary["deaths"] <= 1 and not result.errors


def quality(result: godot.PlaytestResult) -> tuple[int, int, float]:
    """Higher is better: levels finished first, then fewer deaths, then a higher lowest-health point."""
    summary = summarize(result)
    lowest = [float(r.get("min_health_pct", 0)) for r in result.levels]
    average_lowest = sum(lowest) / len(lowest) if lowest else 0.0
    return summary["levels_passed"] - len(result.errors), -summary["deaths"], average_lowest


async def _skipped(note: str) -> Outcome:
    return Outcome(output={"skipped": note})


async def _test_game(run_id: uuid.UUID, project_id: uuid.UUID, brief: GameBrief) -> None:
    gdd_doc = latest_document(project_id, "gdd")
    world_doc = latest_document(project_id, "world")
    code_doc = latest_document(project_id, "code")
    if gdd_doc is None or world_doc is None or code_doc is None:
        raise RuntimeError("Generate the game code first.")
    if godot.find_godot() is None:
        raise RuntimeError("Godot is not installed, so the game can't be play-tested.")
    gdd, world, code = gdd_doc.content, world_doc.content, code_doc.content
    items = project.item_names(world)
    level_count = len(world["world"]["levels"])
    version = godot.engine_version()
    art_doc = latest_document(project_id, "art")
    art = art_doc.content if art_doc else None

    team = programmers(brief, gdd, world, items)
    by_key: dict[str, Programmer] = {p.key: p for p in team}
    targets = {p.key: p.path for p in team}
    scripts: dict[str, ScriptFile] = {
        p.path: ScriptFile(code=code["files"][p.path], notes=code.get("notes", {}).get(p.path, ""))
        for p in team
        if p.path in code["files"]
    }

    def files() -> dict[str, str]:
        return project.assemble(gdd, world, {path: s.code for path, s in scripts.items()}, version, art)

    async def play() -> Outcome:
        result = await asyncio.to_thread(godot.playtest, files())
        return Outcome(output=summarize(result), value=result, provider="godot", model=f"Godot {version}")

    before: godot.PlaytestResult = (await tracked(run_id, "playtest", play)).value
    current = before
    rounds: list[dict[str, Any]] = []
    history: dict[str, list[str]] = {}
    last_smoke: godot.SmokeResult | None = None
    changed = False

    for n in range(1, MAX_ROUNDS + 1):
        suffix = _round_suffix(n)
        if n > 1 and _all_good(current, level_count):
            for step in ("analysis", "balance", "retest"):
                update_task(run_id, f"{step}{suffix}", status="skipped", output={"skipped": "Every level already passes."})
            continue

        analysis: A.TestReport = (
            await tracked(
                run_id,
                f"analysis{suffix}",
                lambda: llm(
                    "reasoning",
                    A.TESTING_AGENT,
                    A.analysis_prompt(
                        brief, gdd, world, current.levels, {p: s.code for p, s in scripts.items()}, targets, history
                    ),
                    A.TestReport,
                    temperature=0.2,
                    check=A.analysis_check(targets),
                ),
            )
        ).value

        changes: dict[str, list[str]] = {}
        for issue in analysis.issues:
            if issue.severity in FIX_SEVERITIES:
                for target in issue.targets:
                    if target in by_key:
                        changes.setdefault(target, []).append(A.feedback_for(issue))
        state: dict[str, Any] = {"revised": [], "kept": [], "reverted": False, "worse": False}
        round_start = dict(scripts)

        async def balance() -> Outcome:
            nonlocal last_smoke
            if not changes:
                return Outcome(output={"revised": [], "note": "No critical or major issues to fix."})
            snapshot = dict(scripts)
            fixers = [by_key[key] for key in changes]
            results = await asyncio.gather(
                *(write_script(p, scripts[p.path], changes[p.key]) for p in fixers), return_exceptions=True
            )
            outcomes = []
            for programmer, result in zip(fixers, results):
                if isinstance(result, BaseException):
                    logger.warning("Balance fix for %s failed: %s", programmer.path, result)
                    state["kept"].append(programmer.key)
                    continue
                scripts[programmer.path] = result.value
                state["revised"].append(programmer.key)
                outcomes.append(result)
            # The changed game must still pass the engine check; otherwise undo this round.
            smoke = await asyncio.to_thread(godot.smoke_test, files(), level_count)
            smoke, fix_rounds, fixes = await repair(team, scripts, files, level_count, smoke)
            outcomes += fixes
            if not smoke.passed:
                scripts.clear()
                scripts.update(snapshot)
                state["revised"] = []
                state["reverted"] = True
                smoke = await asyncio.to_thread(godot.smoke_test, files(), level_count)
            last_smoke = smoke
            return combine(
                outcomes,
                {
                    "revised": state["revised"],
                    "kept_original": state["kept"],
                    "reverted": state["reverted"],
                    "engine_check_passed": smoke.passed,
                    "engine_fix_rounds": fix_rounds,
                },
            )

        await tracked(run_id, f"balance{suffix}", balance)

        if state["revised"]:
            previous_result, kept_scripts = current, dict(round_start)

            async def retest() -> Outcome:
                nonlocal current, last_smoke
                result = await asyncio.to_thread(godot.playtest, files())
                summary = summarize(result)
                if quality(result) < quality(previous_result):
                    # The changes made the game worse: undo them and keep the earlier version.
                    scripts.clear()
                    scripts.update(kept_scripts)
                    state["worse"] = True
                    last_smoke = await asyncio.to_thread(godot.smoke_test, files(), level_count)
                    summary["undone"] = "These changes made the game worse, so they were undone."
                else:
                    current = result
                return Outcome(output=summary, value=result, provider="godot", model=f"Godot {version}")

            await tracked(run_id, f"retest{suffix}", retest)
            if state.get("worse"):
                state["revised"] = []
            else:
                changed = True
                for key, notes in changes.items():
                    if key in state["revised"]:
                        history.setdefault(key, []).extend(notes)
        else:
            await tracked(run_id, f"retest{suffix}", lambda: _skipped("Nothing changed, so the last play-test stands."))

        rounds.append(
            {
                "round": n,
                "analysis": analysis.model_dump(),
                "changes": {k: v for k, v in changes.items()},
                "revised": state["revised"],
                "reverted": state["reverted"],
                "undone_as_worse": state["worse"],
                "after": summarize(current),
            }
        )

    async def report() -> Outcome:
        code_version = code_doc.version
        if changed and last_smoke is not None:
            code_version, _ = await save_code(run_id, project_id, gdd_doc, world_doc, scripts, files(), last_smoke, 0)
        document = {
            "schema_version": 2,
            "code_version_tested": code_doc.version,
            "code_version_after": code_version,
            "bot": A.BOT_DESCRIPTION,
            "level_names": {l["id"]: l["name"] for l in world["world"]["levels"]},
            "before": summarize(before),
            "after": summarize(current),
            "rounds": rounds,
            "revised": sorted({key for r in rounds for key in r["revised"]}),
        }
        version = save_document(project_id, run_id, "test", document)
        return Outcome(
            output={
                "version": version,
                "levels_passed_before": document["before"]["levels_passed"],
                "levels_passed_after": document["after"]["levels_passed"],
                "code_version": code_version,
            }
        )

    await tracked(run_id, "report", report)


async def run_test_pipeline(run_id: uuid.UUID) -> None:
    await execute_run(run_id, _test_game, ProjectStatus.tested)


def run_test_pipeline_sync(run_id: uuid.UUID) -> None:
    """Entry point for FastAPI background tasks (runs in a worker thread)."""
    run_sync(run_test_pipeline, run_id)
