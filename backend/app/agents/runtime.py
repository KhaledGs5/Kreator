"""Shared machinery for agent workflows: task tracking, LLM calls and run lifecycle.

Each workflow (GDD, world & characters, ...) is a coroutine that calls `tracked()`
for every step, so the studio can show each small agent's progress live.
"""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel
from sqlalchemy import func, select

from app.db import session as db_session
from app.llm.router import router
from app.models.generation import AgentTask, DesignDocument, GenerationRun
from app.models.project import Project, ProjectStatus

logger = logging.getLogger(__name__)

# Runs executing in this process. A run that the database says is active but that
# isn't in this set was interrupted (e.g. the server restarted). Assumes one backend process.
ACTIVE_RUNS: set[uuid.UUID] = set()

SYSTEM = (
    "You are {agent}, one specialist on a small team designing a video game. "
    "Write only your part. Be concrete and specific to this game; never use generic filler. "
    "Keep it achievable for a small team. Keep every text field short (one to three sentences). "
    "Reply with JSON only."
)


@dataclass(frozen=True)
class GameBrief:
    name: str
    description: str
    genre: str
    game_engine: str
    platform: str

    def render(self) -> str:
        return (
            f"Working name: {self.name}\n"
            f"Genre: {self.genre}\n"
            f"Engine: {self.game_engine}\n"
            f"Platform: {self.platform}\n"
            f"Idea: {self.description}"
        )


@dataclass
class Outcome:
    output: dict[str, Any] | None
    value: Any = None
    provider: str | None = None
    model: str | None = None
    attempts: int = 0
    tokens: int = 0


def now() -> datetime:
    return datetime.now(timezone.utc)


def update_task(run_id: uuid.UUID, key: str, **fields: Any) -> None:
    with db_session.SessionLocal() as db:
        task = db.scalar(select(AgentTask).where(AgentTask.run_id == run_id, AgentTask.key == key))
        if task is None:
            return
        for name, value in fields.items():
            setattr(task, name, value)
        db.commit()


async def tracked(run_id: uuid.UUID, key: str, work: Callable[[], Awaitable[Outcome]]) -> Outcome:
    """Run one agent step, recording its status, model, attempts and output."""
    update_task(run_id, key, status="running", started_at=now())
    try:
        outcome = await work()
    except Exception as error:
        update_task(run_id, key, status="failed", error=str(error)[:2000], finished_at=now())
        raise
    update_task(
        run_id,
        key,
        status="completed",
        output=outcome.output,
        provider=outcome.provider,
        model=outcome.model,
        attempts=outcome.attempts,
        tokens=outcome.tokens,
        finished_at=now(),
    )
    return outcome


async def llm(
    role: str,
    agent: str,
    prompt: str,
    schema: type[BaseModel],
    *,
    temperature: float = 0.7,
    check: Callable[[Any], str | None] | None = None,
    images: list[bytes] | None = None,
    max_attempts: int = 6,
) -> Outcome:
    result = await router.complete_json(
        role,
        SYSTEM.format(agent=agent),
        prompt,
        schema,
        temperature=temperature,
        check=check,
        images=images,
        max_attempts=max_attempts,
    )
    return Outcome(
        output=result.value.model_dump(),
        value=result.value,
        provider=result.provider,
        model=result.model,
        attempts=result.attempts,
        tokens=result.tokens,
    )


def combine(outcomes: list[Outcome], output: dict[str, Any]) -> Outcome:
    """Summarise several LLM calls made inside one task (e.g. parallel revisions)."""
    used = [o for o in outcomes if o.model]
    return Outcome(
        output=output,
        provider=", ".join(sorted({o.provider for o in used if o.provider})) or None,
        model=", ".join(sorted({o.model for o in used if o.model})) or None,
        attempts=sum(o.attempts for o in outcomes),
        tokens=sum(o.tokens for o in outcomes),
    )


def latest_document(project_id: uuid.UUID, kind: str) -> DesignDocument | None:
    with db_session.SessionLocal() as db:
        return db.scalar(
            select(DesignDocument)
            .where(DesignDocument.project_id == project_id, DesignDocument.kind == kind)
            .order_by(DesignDocument.version.desc())
            .limit(1)
        )


def save_document(project_id: uuid.UUID, run_id: uuid.UUID, kind: str, content: dict[str, Any]) -> int:
    """Store a new version of a document and return its version number."""
    with db_session.SessionLocal() as db:
        latest = db.scalar(
            select(func.max(DesignDocument.version)).where(
                DesignDocument.project_id == project_id, DesignDocument.kind == kind
            )
        )
        version = (latest or 0) + 1
        db.add(DesignDocument(project_id=project_id, run_id=run_id, kind=kind, version=version, content=content))
        db.commit()
    return version


Workflow = Callable[[uuid.UUID, uuid.UUID, GameBrief], Awaitable[None]]


async def execute_run(run_id: uuid.UUID, workflow: Workflow, success_status: ProjectStatus | None) -> None:
    """Run a workflow, then mark the run (and, unless success_status is None, the project) done or failed."""
    try:
        with db_session.SessionLocal() as db:
            run = db.get(GenerationRun, run_id)
            project = db.get(Project, run.project_id)
            project_id = project.id
            brief = GameBrief(
                name=project.name,
                description=project.description,
                genre=project.genre,
                game_engine=project.game_engine.value,
                platform=project.platform.value,
            )
            run.status = "running"
            run.started_at = now()
            db.commit()

        await workflow(run_id, project_id, brief)

        with db_session.SessionLocal() as db:
            run = db.get(GenerationRun, run_id)
            run.status = "completed"
            run.finished_at = now()
            if success_status is not None:
                db.get(Project, project_id).status = success_status
            db.commit()
    except Exception as error:
        logger.exception("Run %s failed", run_id)
        with db_session.SessionLocal() as db:
            run = db.get(GenerationRun, run_id)
            if run is not None:
                run.status = "failed"
                run.error = str(error)[:2000]
                run.finished_at = now()
                for task in run.tasks:
                    if task.status in ("pending", "running"):
                        task.status = "skipped"
                project = db.get(Project, run.project_id)
                if project is not None and success_status is not None:
                    project.status = ProjectStatus.failed
                db.commit()
    finally:
        ACTIVE_RUNS.discard(run_id)


# Called (in the worker thread) after every run ends, e.g. to start the next queued change.
AFTER_RUN: list[Callable[[uuid.UUID], None]] = []


def run_sync(run: Callable[[uuid.UUID], Awaitable[None]], run_id: uuid.UUID) -> None:
    """Entry point for FastAPI background tasks (runs in a worker thread)."""
    asyncio.run(run(run_id))
    for hook in AFTER_RUN:
        try:
            hook(run_id)
        except Exception:
            logger.exception("After-run hook failed for run %s", run_id)
