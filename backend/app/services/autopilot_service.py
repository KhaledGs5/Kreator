"""Autopilot: from a one-line idea to a finished, released game with nobody in the loop.

Each step starts the moment the one before it finishes (an after-run hook, like the change queue):
design document → world & characters → game code → art (painted art, 3D casting, atmosphere, visual review)
→ play-test → release build. A step that fails is tried once more; a second failure stops the autopilot
with a note saying where and why, and pressing it again continues from there.
"""

import logging
import uuid
from collections.abc import Callable
from functools import partial

from sqlalchemy.orm import Session

from app.agents.art.pipeline import run_art_pipeline_sync
from app.agents.build.pipeline import run_build_pipeline_sync
from app.agents.code.pipeline import run_code_pipeline_sync
from app.agents.design.pipeline import run_design_pipeline_sync
from app.agents.gdd.pipeline import run_gdd_pipeline_sync
from app.agents.runtime import AFTER_RUN
from app.agents.testing.pipeline import run_test_pipeline_sync
from app.db import session as db_session
from app.llm.router import LLMUnavailableError
from app.models.generation import RUN_ACTIVE, GenerationRun
from app.models.project import Project, ProjectStatus
from app.services.generation_service import GenerationConflictError, generation_service

logger = logging.getLogger(__name__)

Job = Callable[[], None]

# (run kind, document it produces, label, start, runner)
STEPS = [
    ("gdd", "gdd", "design document", generation_service.start_gdd, run_gdd_pipeline_sync),
    ("design", "world", "world and characters", generation_service.start_design, run_design_pipeline_sync),
    ("code", "code", "game code", generation_service.start_code, run_code_pipeline_sync),
    ("art", "art", "art", generation_service.start_art, run_art_pipeline_sync),
    ("test", "test", "play-test", generation_service.start_test, run_test_pipeline_sync),
    ("build", "build", "release build", generation_service.start_build, run_build_pipeline_sync),
]
MAX_TRIES = 2


class AutopilotService:
    def __init__(self) -> None:
        self._failures: dict[tuple[uuid.UUID, str], int] = {}

    def next_step(self, db: Session, project: Project):
        for step in STEPS:
            if generation_service.latest_document(db, project.id, step[1]) is None:
                return step
        return None

    def progress(self, db: Session, project: Project) -> dict:
        done = [s[2] for s in STEPS if generation_service.latest_document(db, project.id, s[1]) is not None]
        step = self.next_step(db, project)
        return {"done": len(done), "total": len(STEPS), "next": step[2] if step else None}

    def start(self, db: Session, project: Project) -> Job | None:
        project.autopilot = True
        project.autopilot_note = None
        for step in STEPS:
            self._failures.pop((project.id, step[0]), None)
        job = self._advance(db, project)
        db.commit()
        return job

    def stop(self, db: Session, project: Project) -> None:
        project.autopilot = False
        project.autopilot_note = "Stopped. Press Finish automatically to continue from here."
        db.commit()

    def _busy(self, db: Session, project: Project) -> bool:
        run = generation_service.latest_run(db, project.id)
        return run is not None and run.status in RUN_ACTIVE

    def _advance(self, db: Session, project: Project) -> Job | None:
        """Start the next missing step, unless something is already running (it continues afterwards)."""
        if self._busy(db, project):
            return None
        step = self.next_step(db, project)
        if step is None:
            project.autopilot = False
            project.autopilot_note = "Finished: the game is designed, built, drawn, play-tested and packaged."
            project.status = ProjectStatus.completed
            return None
        kind, _, label, start, runner = step
        try:
            run = start(db, project)
        except (GenerationConflictError, LLMUnavailableError) as error:
            project.autopilot = False
            project.autopilot_note = f"Stopped before the {label}: {error}"
            return None
        project.autopilot_note = f"Working on the {label}..."
        return partial(runner, run.id)

    def after_run(self, run_id: uuid.UUID) -> None:
        """After-run hook: keep going, retry a failed step once, or stop with a reason."""
        with db_session.SessionLocal() as db:
            run = db.get(GenerationRun, run_id)
            project = db.get(Project, run.project_id) if run is not None else None
            if project is None or not project.autopilot:
                return
            if run.status == "failed" and run.kind in {s[0] for s in STEPS}:
                key = (project.id, run.kind)
                self._failures[key] = self._failures.get(key, 0) + 1
                if self._failures[key] >= MAX_TRIES:
                    label = next(s[2] for s in STEPS if s[0] == run.kind)
                    project.autopilot = False
                    project.autopilot_note = f"Stopped: the {label} failed twice. {(run.error or '')[:400]}"
                    db.commit()
                    return
                logger.info("Autopilot: %s failed, trying it once more", run.kind)
            job = self._advance(db, project)
            db.commit()
        if job is not None:
            job()


autopilot_service = AutopilotService()
AFTER_RUN.append(autopilot_service.after_run)
