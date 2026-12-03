"""World & characters workflow, built on the GDD.

plan:     World Architect ‖ Character Lead
build:    one Level Designer per level ‖ Player, Enemy and NPC designers
review:   Critic checks levels and characters against each other and the GDD
revision: only flagged parts are rebuilt, with the critic's feedback
merge:    one versioned "world" document
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel

from app.agents.design import agents as A
from app.agents.design.schemas import (
    LEVEL_COUNT,
    CharacterRoster,
    DesignReview,
    EnemyRoster,
    LevelSpec,
    NpcRoster,
    PlayerCharacter,
    WorldPlan,
)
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
from app.models.project import ProjectStatus

logger = logging.getLogger(__name__)

TASK_PLAN: list[tuple[str, str, str, str]] = [
    ("world_plan", "World plan", "World Architect", "plan"),
    ("roster", "Character roster", "Character Lead", "plan"),
    *[(f"level_{i + 1}", f"Level {i + 1}", "Level Designer", "build") for i in range(LEVEL_COUNT)],
    ("player", "Player character", "Character Designer", "build"),
    ("enemies", "Enemies", "Enemy Designer", "build"),
    ("npcs", "NPCs", "NPC Designer", "build"),
    ("review", "Design review", "Critic Agent", "review"),
    ("revision", "Targeted revisions", "Design Agents", "revision"),
    ("merge", "Merge world & cast", "Merger", "merge"),
]


class MissingGddError(Exception):
    """The world can't be designed before the GDD exists."""


@dataclass
class Builder:
    """One build-phase agent. `make(previous, feedback)` drafts or revises its part."""

    key: str  # task key
    target: str  # name the critic uses for it
    make: Callable[[BaseModel | None, list[str] | None], Awaitable[Outcome]]


def _builders(brief: GameBrief, gdd: dict, plan: WorldPlan, roster: CharacterRoster) -> list[Builder]:
    builders: list[Builder] = []

    for i, outline in enumerate(plan.levels):

        def make_level(previous, feedback, outline=outline):
            return llm(
                "fast",
                A.LEVEL_DESIGNER,
                A.level_prompt(brief, gdd, plan, outline, roster, previous, feedback),
                LevelSpec,
                check=A.level_check(outline, roster),
            )

        builders.append(Builder(f"level_{i + 1}", outline.id, make_level))

    builders.append(
        Builder(
            "player",
            "player",
            lambda previous, feedback: llm(
                "fast",
                A.PLAYER_DESIGNER,
                A.player_prompt(brief, gdd, roster, previous, feedback),
                PlayerCharacter,
                check=A.player_check(roster),
            ),
        )
    )
    builders.append(
        Builder(
            "enemies",
            "enemies",
            lambda previous, feedback: llm(
                "fast",
                A.ENEMY_DESIGNER,
                A.enemies_prompt(brief, gdd, roster, previous, feedback),
                EnemyRoster,
                check=A.enemies_check(roster),
            ),
        )
    )

    async def make_npcs(previous, feedback) -> Outcome:
        if not roster.npcs:
            empty = NpcRoster(npcs=[])
            return Outcome(output=empty.model_dump(), value=empty)
        return await llm(
            "fast",
            A.NPC_DESIGNER,
            A.npcs_prompt(brief, gdd, roster, previous, feedback),
            NpcRoster,
            check=A.npcs_check(roster),
        )

    builders.append(Builder("npcs", "npcs", make_npcs))
    return builders


async def _gather_or_raise(coros: list[Awaitable[Outcome]], what: str) -> list[Outcome]:
    """Run in parallel; let every agent finish, then fail if any of them did."""
    results = await asyncio.gather(*coros, return_exceptions=True)
    failures = [r for r in results if isinstance(r, BaseException)]
    if failures:
        raise RuntimeError(f"{len(failures)} {what} agent(s) failed. First error: {failures[0]}")
    return list(results)


async def _revise(builders: list[Builder], parts: dict[str, BaseModel], review: DesignReview) -> Outcome:
    feedback: dict[str, list[str]] = {}
    for issue in review.issues:
        if issue.target in parts:
            feedback.setdefault(issue.target, []).append(f"{issue.problem} Fix: {issue.fix}")

    targets = [b for b in builders if b.target in feedback]
    results = await asyncio.gather(
        *(b.make(parts[b.target], feedback[b.target]) for b in targets), return_exceptions=True
    )
    revised, kept, outcomes = [], [], []
    for builder, result in zip(targets, results):
        if isinstance(result, BaseException):
            logger.warning("Revision of %s failed: %s", builder.target, result)
            kept.append(builder.target)
            continue
        parts[builder.target] = result.value
        revised.append(builder.target)
        outcomes.append(result)
    return combine(outcomes, {"revised": revised, "kept_original": kept})


async def _design_world(run_id: uuid.UUID, project_id: uuid.UUID, brief: GameBrief) -> None:
    gdd_doc = latest_document(project_id, "gdd")
    if gdd_doc is None:
        raise MissingGddError("Generate the game design document first.")
    gdd = gdd_doc.content

    # Plan: the world layout and the cast are independent, so both leads work at once.
    plan_outcome, roster_outcome = await _gather_or_raise(
        [
            tracked(
                run_id,
                "world_plan",
                lambda: llm("reasoning", A.WORLD_ARCHITECT, A.world_plan_prompt(brief, gdd), WorldPlan),
            ),
            tracked(
                run_id,
                "roster",
                lambda: llm("reasoning", A.CHARACTER_LEAD, A.roster_prompt(brief, gdd), CharacterRoster),
            ),
        ],
        "planning",
    )
    plan: WorldPlan = plan_outcome.value
    roster: CharacterRoster = roster_outcome.value
    for i, outline in enumerate(plan.levels):
        update_task(run_id, f"level_{i + 1}", label=f"Level {i + 1}: {outline.name}"[:100])

    # Build: every level and character group is designed in parallel.
    builders = _builders(brief, gdd, plan, roster)
    results = await _gather_or_raise(
        [tracked(run_id, b.key, lambda b=b: b.make(None, None)) for b in builders], "build"
    )
    parts: dict[str, BaseModel] = {b.target: r.value for b, r in zip(builders, results)}

    def levels() -> dict[str, LevelSpec]:
        return {o.id: parts[o.id] for o in plan.levels}

    review_outcome = await tracked(
        run_id,
        "review",
        lambda: llm(
            "reasoning",
            A.CRITIC,
            A.review_prompt(brief, gdd, plan, levels(), parts["player"], parts["enemies"], parts["npcs"]),
            DesignReview,
            temperature=0.2,
        ),
    )
    review: DesignReview = review_outcome.value

    revision_outcome = await tracked(run_id, "revision", lambda: _revise(builders, parts, review))

    async def merge() -> Outcome:
        document = {
            "schema_version": 1,
            "gdd_version": gdd_doc.version,
            "world": {
                "structure": plan.world_structure,
                "navigation": plan.navigation,
                "levels": [{**o.model_dump(), "layout": levels()[o.id].model_dump()} for o in plan.levels],
            },
            "characters": {
                "player": parts["player"].model_dump(),
                "enemies": [e.model_dump() for e in parts["enemies"].enemies],
                "npcs": [n.model_dump() for n in parts["npcs"].npcs],
            },
            "review": review.model_dump(),
            "revised": revision_outcome.output["revised"] if revision_outcome.output else [],
        }
        version = save_document(project_id, run_id, "world", document)
        return Outcome(output={"version": version, "levels": len(plan.levels)})

    await tracked(run_id, "merge", merge)


async def run_design_pipeline(run_id: uuid.UUID) -> None:
    await execute_run(run_id, _design_world, ProjectStatus.designed)


def run_design_pipeline_sync(run_id: uuid.UUID) -> None:
    """Entry point for FastAPI background tasks (runs in a worker thread)."""
    run_sync(run_design_pipeline, run_id)
