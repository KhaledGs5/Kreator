"""The Testing agent: reads the play-test bot's measurements and names what to change."""

import json
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from app.agents.runtime import GameBrief

TESTING_AGENT = "the Testing Agent"

BOT_DESCRIPTION = (
    "A simple bot played every level with the real controls. It walks to every item, objective marker and NPC, "
    "fights enemies within 4 tiles with the player's attack abilities, heals below 40% health, then waits at the "
    "exit (stepping off and on) until the level ends. Each level is capped at 180 seconds of game time. When the "
    "player dies the bot is revived with full health and keeps going, so deaths are counted rather than ending the run. "
    "A skilled human will do better than the bot, so treat the bot as a cautious beginner."
)

METRICS = (
    "outcome: exited (left through the exit), won, timeout (still in the level after 180 s). "
    "seconds: game time spent. deaths: times the player died. min_health_pct: lowest health reached. "
    "damage_taken: total damage. enemies_killed / enemies_total (summoned enemies count as kills too). "
    "items_collected counts pickups AND enemy drops, so it is normally higher than items_total (which counts only "
    "pickups placed in the level); that is expected, not a bug. objectives_total 0 means the level simply has no "
    "objective list, which is fine. objectives_incomplete: objectives still open at the end. "
    "exit_blocked_seconds: time spent at an exit that wouldn't open. unreachable: targets the bot couldn't reach. "
    "abilities_used: how often each ability fired."
)


class TestIssue(BaseModel):
    severity: str = Field(description="critical (can't finish), major (frustrating or broken balance) or minor")
    level: str = Field(description="a level id, or 'all'")
    problem: str
    evidence: str = Field(description="the play-test numbers that show it")
    fix: str = Field(description="a concrete change, with numbers where possible")
    targets: list[str] = Field(min_length=1, max_length=8, description="a target key of a file that should change")


class TestReport(BaseModel):
    verdict: str = Field(description="playable, needs_work or broken")
    score: int = Field(ge=1, le=10, description="how ready the game is, 1-10")
    summary: str = Field(description="2-3 sentences")
    strengths: list[str] = Field(max_length=4)
    issues: list[TestIssue] = Field(max_length=6)


def _json(data: Any) -> str:
    return json.dumps(data, indent=1, ensure_ascii=False)


def design_summary(gdd: dict, world: dict) -> dict[str, Any]:
    player = world["characters"]["player"]
    return {
        "difficulty_curve": gdd["sections"]["progression"]["difficulty_curve"],
        "win_condition": gdd["sections"]["progression"]["win_condition"],
        "player": {
            "stats": {s["name"]: s["value"] for s in player["stats"]},
            "abilities": [f"{a['id']}: {a['description']}" for a in player["abilities"]],
        },
        "enemies": [
            {"id": e["id"], "health": e["health"], "speed": e["speed"], "max_damage": max((a["damage"] for a in e["attacks"]), default=0)}
            for e in world["characters"]["enemies"]
        ],
        "levels": [
            {"id": l["id"], "name": l["name"], "difficulty": l["difficulty"], "objectives": l["layout"]["objectives"]}
            for l in world["world"]["levels"]
        ],
    }


def analysis_prompt(
    brief: GameBrief,
    gdd: dict,
    world: dict,
    reports: list[dict],
    scripts: dict[str, str],
    targets: dict[str, str],
    history: dict[str, list[str]] | None = None,
) -> str:
    return (
        f"GAME\n{brief.render()}\n\n"
        f"DESIGN\n{_json(design_summary(gdd, world))}\n\n"
        f"HOW THE PLAY-TEST WORKS\n{BOT_DESCRIPTION}\n\nMETRICS\n{METRICS}\n\n"
        f"PLAY-TEST RESULTS (one per level, in order)\n{_json(reports)}\n\n"
        f"GAME CODE\n" + "\n\n".join(f"--- {path}\n{code}" for path, code in scripts.items()) + "\n\n"
        f"TARGET KEYS (file each one controls)\n{_json(targets)}\n\n"
        "YOUR TASK\nJudge whether this game is fun, fair and finishable, using the numbers. A good level: the bot "
        "leaves through the exit, every objective completes, the first level has no deaths, health dips but rarely "
        "below 15%, and later levels are harder than earlier ones without being impossible. Find the most important "
        "problems (at most 6). For each, list every file that should change (e.g. every enemy whose damage is too "
        "high) and give a concrete fix with numbers (e.g. 'lower the_warden damage from 25 to 15', 'start the night "
        "after 30 seconds instead of waiting for an event'). Use target 'design' only for problems no code change "
        "can fix. Don't invent problems the numbers don't show."
        + (f"\n\nEARLIER ROUND\nThese changes were already made in a previous balance round:\n{_json(history)}" if history else "")
    )


def analysis_check(targets: dict[str, str]) -> Callable[[TestReport], str | None]:
    valid = set(targets) | {"design"}

    def check(report: TestReport) -> str | None:
        problems = []
        if report.verdict not in ("playable", "needs_work", "broken"):
            problems.append("verdict must be playable, needs_work or broken")
        for issue in report.issues:
            for target in issue.targets:
                if target not in valid:
                    problems.append(f"target '{target}' is not one of {sorted(valid)}")
            if issue.severity not in ("critical", "major", "minor"):
                problems.append(f"severity '{issue.severity}' must be critical, major or minor")
        return "; ".join(problems) or None

    return check


def feedback_for(issue: TestIssue) -> str:
    return (
        f"Play-test finding ({issue.severity}, level {issue.level}): {issue.problem} "
        f"Evidence: {issue.evidence}. Requested change: {issue.fix}"
    )
