"""Code workflow: turns the GDD and world design into a playable Godot 4 project.

build:   Player, one Enemy programmer per enemy type, and Rules programmer, in parallel
check:   Godot runs the project headless in smoke-test mode
fix:     scripts with engine errors go back to their author (up to MAX_FIX_ROUNDS)
package: the project is saved as a versioned document and written to generated/
"""

import asyncio
import logging
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.agents.code import agents as A
from app.agents.code import godot, project
from app.agents.code.agents import ScriptFile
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
)
from app.models.project import ProjectStatus

logger = logging.getLogger(__name__)

MAX_FIX_ROUNDS = 3
GENERATED_DIR = godot.REPO_ROOT / "generated"


def task_plan(world: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    return [
        ("player", "Player script", "Player Programmer", "build"),
        *[
            (f"enemy_{e['id']}", f"Enemy: {e['name']}"[:100], "Enemy Programmer", "build")
            for e in world["characters"]["enemies"]
        ],
        ("rules", "Game rules", "Rules Programmer", "build"),
        ("engine_check", "Godot smoke test", "Godot engine", "check"),
        ("fix", "Fix engine errors", "Code Agents", "fix"),
        ("package", "Package project", "Builder", "package"),
    ]


def output_dir(project_id: uuid.UUID, title: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "game"
    return GENERATED_DIR / f"{slug}-{str(project_id)[:8]}"


@dataclass
class Programmer:
    """One code agent and the file it owns."""

    key: str
    path: str
    agent: str
    prompt: Any  # (previous, feedback) -> str
    check: Any


def programmers(brief: GameBrief, gdd: dict, world: dict, items: list[str]) -> list[Programmer]:
    player = world["characters"]["player"]
    enemies = world["characters"]["enemies"]
    team = [
        Programmer(
            "player",
            project.PLAYER_PATH,
            A.PLAYER_PROGRAMMER,
            lambda previous, feedback: A.player_prompt(brief, player, items, previous, feedback),
            A.player_check(player, items),
        )
    ]
    for enemy in enemies:
        others = [e["id"] for e in enemies if e["id"] != enemy["id"]]
        team.append(
            Programmer(
                f"enemy_{enemy['id']}",
                project.enemy_path(enemy["id"]),
                A.ENEMY_PROGRAMMER,
                lambda previous, feedback, enemy=enemy, others=others: A.enemy_prompt(
                    brief, enemy, others, items, previous, feedback
                ),
                A.enemy_check(enemy, items),
            )
        )
    team.append(
        Programmer(
            "rules",
            project.RULES_PATH,
            A.RULES_PROGRAMMER,
            lambda previous, feedback: A.rules_prompt(brief, gdd, world, items, previous, feedback),
            A.rules_check(world, items),
        )
    )
    return team


def write_script(programmer: Programmer, previous: ScriptFile | None = None, feedback: list[str] | None = None):
    # Code needs precision more than creativity.
    return llm(
        "fast",
        programmer.agent,
        programmer.prompt(previous, feedback),
        ScriptFile,
        temperature=0.3,
        check=programmer.check,
    )


def _check_summary(result: godot.SmokeResult, rounds: int) -> dict[str, Any]:
    return {
        "ran": result.ran,
        "passed": result.passed,
        "levels_ok": result.levels_ok,
        "errors": [e.render() for e in result.errors[:30]],
        "fix_rounds": rounds,
        "log_tail": result.log_tail,
    }


async def _generate_code(run_id: uuid.UUID, project_id: uuid.UUID, brief: GameBrief) -> None:
    gdd_doc = latest_document(project_id, "gdd")
    world_doc = latest_document(project_id, "world")
    if gdd_doc is None or world_doc is None:
        raise RuntimeError("Design the world and characters first.")
    gdd, world = gdd_doc.content, world_doc.content
    items = project.item_names(world)
    level_count = len(world["world"]["levels"])
    version = godot.engine_version()
    art_doc = latest_document(project_id, "art")
    art = art_doc.content if art_doc else None

    # Build: every script is written in parallel by its own agent.
    team = programmers(brief, gdd, world, items)
    results = await asyncio.gather(
        *(tracked(run_id, p.key, lambda p=p: write_script(p)) for p in team), return_exceptions=True
    )
    failures = [r for r in results if isinstance(r, BaseException)]
    if failures:
        raise RuntimeError(f"{len(failures)} code agent(s) failed. First error: {failures[0]}")
    scripts: dict[str, ScriptFile] = {p.path: r.value for p, r in zip(team, results)}

    def files() -> dict[str, str]:
        return project.assemble(gdd, world, {path: s.code for path, s in scripts.items()}, version, art)

    # Check: run the real engine.
    async def engine_check() -> Outcome:
        result = await asyncio.to_thread(godot.smoke_test, files(), level_count)
        return Outcome(output=_check_summary(result, 0), value=result, provider="godot", model=f"Godot {version}")

    check_outcome = await tracked(run_id, "engine_check", engine_check)
    result: godot.SmokeResult = check_outcome.value
    fix_rounds = 0

    # Fix: send each file's engine errors back to the agent that wrote it, then re-check.
    async def fix() -> Outcome:
        nonlocal result, fix_rounds
        result, fix_rounds, outcomes = await repair(team, scripts, files, level_count, result)
        summary = {"rounds": fix_rounds, "passed": result.passed, "remaining_errors": len(result.errors)}
        if not result.ran:
            summary["skipped"] = "Godot not available"
        return combine(outcomes, summary)

    await tracked(run_id, "fix", fix)

    async def package() -> Outcome:
        doc_version, count = await save_code(
            run_id, project_id, gdd_doc, world_doc, scripts, files(), result, fix_rounds
        )
        return Outcome(output={"version": doc_version, "files": count, "passed": result.passed})

    await tracked(run_id, "package", package)


async def repair(
    team: list[Programmer],
    scripts: dict[str, ScriptFile],
    files: Callable[[], dict[str, str]],
    level_count: int,
    result: godot.SmokeResult,
    max_rounds: int = MAX_FIX_ROUNDS,
) -> tuple[godot.SmokeResult, int, list[Outcome]]:
    """Send each file's engine errors back to its author and re-check, until clean or out of rounds."""
    outcomes: list[Outcome] = []
    rounds = 0
    while result.ran and not result.passed and rounds < max_rounds:
        broken = [p for p in team if result.errors_for(p.path)]
        if not broken:
            break  # remaining errors aren't in agent-written files
        rounds += 1
        fixes = await asyncio.gather(
            *(write_script(p, scripts[p.path], result.errors_for(p.path)) for p in broken), return_exceptions=True
        )
        for programmer, fixed in zip(broken, fixes):
            if isinstance(fixed, BaseException):
                logger.warning("Fix for %s failed: %s", programmer.path, fixed)
                continue
            scripts[programmer.path] = fixed.value
            outcomes.append(fixed)
        result = await asyncio.to_thread(godot.smoke_test, files(), level_count)
    return result, rounds, outcomes


async def save_code(
    run_id: uuid.UUID,
    project_id: uuid.UUID,
    gdd_doc: Any,
    world_doc: Any,
    scripts: dict[str, ScriptFile],
    all_files: dict[str, str],
    result: godot.SmokeResult,
    rounds: int,
) -> tuple[int, int]:
    """Save a new code version and write it to generated/. Returns (version, file count)."""
    directory = output_dir(project_id, world_title(gdd_doc.content))
    await asyncio.to_thread(project.write_project, all_files, directory)
    document = {
        "schema_version": 1,
        "engine": "godot",
        "engine_version": godot.engine_version(),
        "gdd_version": gdd_doc.version,
        "world_version": world_doc.version,
        "files": all_files,
        "generated_files": sorted(scripts),
        "notes": {path: s.notes for path, s in scripts.items()},
        "check": _check_summary(result, rounds),
        "output_dir": str(directory),
    }
    return save_document(project_id, run_id, "code", document), len(all_files)


def world_title(gdd: dict[str, Any]) -> str:
    return gdd["concept"]["title"]


async def run_code_pipeline(run_id: uuid.UUID) -> None:
    await execute_run(run_id, _generate_code, ProjectStatus.generated)


def run_code_pipeline_sync(run_id: uuid.UUID) -> None:
    """Entry point for FastAPI background tasks (runs in a worker thread)."""
    run_sync(run_code_pipeline, run_id)
