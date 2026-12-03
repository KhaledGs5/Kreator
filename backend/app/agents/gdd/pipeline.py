"""The GDD workflow: concept → parallel section agents → critic → targeted revisions → merge."""

import asyncio
import logging
import uuid

from pydantic import BaseModel

from app.agents.gdd import agents as A
from app.agents.gdd.schemas import Concept, Review
from app.agents.runtime import GameBrief, Outcome, combine, execute_run, llm, save_document, tracked, run_sync
from app.models.project import ProjectStatus

logger = logging.getLogger(__name__)

# (key, label, agent, phase) for every task, in display order.
TASK_PLAN: list[tuple[str, str, str, str]] = [
    ("concept", "Concept", "Concept Agent", "concept"),
    *[(a.key, a.label, a.agent, "sections") for a in A.SECTION_AGENTS],
    ("review", "Consistency review", "Critic Agent", "review"),
    ("revision", "Targeted revisions", "Section Agents", "revision"),
    ("merge", "Merge document", "Merger", "merge"),
]


async def _revise(brief: GameBrief, concept: Concept, sections: dict[str, BaseModel], review: Review) -> Outcome:
    """Re-run only the section agents the critic flagged, with its feedback."""
    feedback: dict[str, list[str]] = {}
    for issue in review.issues:
        if issue.section in sections:
            feedback.setdefault(issue.section, []).append(f"{issue.problem} Fix: {issue.fix}")

    targets = [a for a in A.SECTION_AGENTS if a.key in feedback]
    results = await asyncio.gather(
        *(
            llm("fast", a.agent, A.section_prompt(brief, concept, a, sections[a.key], feedback[a.key]), a.schema)
            for a in targets
        ),
        return_exceptions=True,
    )

    revised, kept, outcomes = [], [], []
    for agent, result in zip(targets, results):
        if isinstance(result, BaseException):
            # A failed revision isn't fatal: the original draft is still usable.
            logger.warning("Revision of %s failed: %s", agent.key, result)
            kept.append(agent.key)
            continue
        sections[agent.key] = result.value
        revised.append(agent.key)
        outcomes.append(result)

    return combine(outcomes, {"revised": revised, "kept_original": kept})


async def _write_gdd(run_id: uuid.UUID, project_id: uuid.UUID, brief: GameBrief) -> None:
    concept_outcome = await tracked(
        run_id, "concept", lambda: llm("reasoning", A.CONCEPT_AGENT, A.concept_prompt(brief), Concept)
    )
    concept: Concept = concept_outcome.value

    # Fan out: every section agent works in parallel from the same concept.
    async def write_section(agent: A.SectionAgent) -> Outcome:
        return await tracked(
            run_id, agent.key, lambda: llm("fast", agent.agent, A.section_prompt(brief, concept, agent), agent.schema)
        )

    results = await asyncio.gather(*(write_section(a) for a in A.SECTION_AGENTS), return_exceptions=True)
    failures = [r for r in results if isinstance(r, BaseException)]
    if failures:
        raise RuntimeError(f"{len(failures)} section agent(s) failed. First error: {failures[0]}")
    sections: dict[str, BaseModel] = {a.key: r.value for a, r in zip(A.SECTION_AGENTS, results)}

    review_outcome = await tracked(
        run_id,
        "review",
        lambda: llm("reasoning", A.CRITIC_AGENT, A.review_prompt(brief, concept, sections), Review, temperature=0.2),
    )
    review: Review = review_outcome.value

    revision_outcome = await tracked(run_id, "revision", lambda: _revise(brief, concept, sections, review))

    # Fan in: assemble one document from the concept and the (revised) sections.
    async def merge() -> Outcome:
        document = {
            "schema_version": 1,
            "title": concept.title,
            "concept": concept.model_dump(),
            "sections": {key: section.model_dump() for key, section in sections.items()},
            "review": review.model_dump(),
            "revised_sections": revision_outcome.output["revised"] if revision_outcome.output else [],
        }
        version = save_document(project_id, run_id, "gdd", document)
        return Outcome(output={"version": version, "sections": len(sections)})

    await tracked(run_id, "merge", merge)


async def run_gdd_pipeline(run_id: uuid.UUID) -> None:
    await execute_run(run_id, _write_gdd, ProjectStatus.planned)


def run_gdd_pipeline_sync(run_id: uuid.UUID) -> None:
    """Entry point for FastAPI background tasks (runs in a worker thread)."""
    run_sync(run_gdd_pipeline, run_id)
