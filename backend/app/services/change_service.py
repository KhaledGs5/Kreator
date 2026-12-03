import logging
import threading
import uuid
from collections.abc import Callable
from functools import partial

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.change.pipeline import KINDS, PLAN_TASKS, apply_tasks, run_apply_sync, run_plan_sync
from app.agents.runtime import AFTER_RUN
from app.db import session as db_session
from app.llm.painter import painter
from app.llm.router import LLMUnavailableError
from app.models.change import CHANGE_ACTIVE, ChangeRequest
from app.models.generation import RUN_ACTIVE, DesignDocument, GenerationRun
from app.models.project import GameEngine, Platform, Project
from app.services.generation_service import GenerationConflictError, generation_service

logger = logging.getLogger(__name__)

# A run to start in the background once the request's transaction is committed.
Job = Callable[[], None]


class ChangeService:
    """Change requests: plan → (user approves) → apply → undo, any number of them, queued one at a time."""

    def list(self, db: Session, project_id: uuid.UUID, limit: int = 30) -> list[ChangeRequest]:
        self._reconcile(db, project_id)
        return list(
            db.scalars(
                select(ChangeRequest)
                .where(ChangeRequest.project_id == project_id)
                .order_by(ChangeRequest.created_at.desc())
                .limit(limit)
            )
        )

    def get(self, db: Session, project_id: uuid.UUID, change_id: uuid.UUID) -> ChangeRequest | None:
        change = db.get(ChangeRequest, change_id)
        return change if change is not None and change.project_id == project_id else None

    def plan(self, db: Session, project: Project, request: str) -> tuple[ChangeRequest, Job | None]:
        if generation_service.latest_document(db, project.id, "gdd") is None:
            raise GenerationConflictError("Generate the design document first; there is nothing to change yet.")
        change = ChangeRequest(project_id=project.id, request=request.strip(), status="queued", queued_action="plan")
        db.add(change)
        db.flush()
        job = self._begin(db, project, change)
        db.commit()
        return change, job

    def apply(self, db: Session, project: Project, change: ChangeRequest) -> tuple[ChangeRequest, Job | None]:
        if change.status != "proposed":
            raise GenerationConflictError(f"Only a proposed change can be applied (this one is {change.status}).")
        change.status, change.queued_action = "queued", "apply"
        job = self._begin(db, project, change)
        db.commit()
        return change, job

    def repaint(self, db: Session, project: Project, asset_id: str, note: str) -> tuple[ChangeRequest, Job | None]:
        """Make one art asset again (with an optional note), as a ready-planned change: no router needed,
        and it is queued, checked, versioned and undoable like any other change."""
        art = generation_service.latest_document(db, project.id, "art")
        asset = next((a for a in (art.content.get("assets", []) if art else []) if a["id"] == asset_id), None)
        if asset is None:
            raise GenerationConflictError(f"There is no art asset '{asset_id}'.")
        if asset.get("webp") and painter.configured() and not painter.enabled():
            raise GenerationConflictError(
                "Today's free images are used up, so it can't be painted right now. They reset at 00:00 UTC."
            )
        note = note.strip()
        instruction = note or "Make it again, better: a clearer silhouette, more detail, and a closer match to the style."
        plan = {
            "understood": True,
            "summary": f"Repaint {asset['name']}" + (f": {note}" if note else "."),
            "question": "",
            "tasks": [{"target": f"art.{asset_id}", "action": "edit", "instruction": instruction, "layer": "art", "agent": "Artist"}],
        }
        change = ChangeRequest(
            project_id=project.id,
            request=f"Repaint {asset['name']}" + (f": {note}" if note else ""),
            status="queued",
            queued_action="apply",
            plan=plan,
            base_versions=self._current_versions(db, project.id),
        )
        db.add(change)
        db.flush()
        job = self._begin(db, project, change)
        db.commit()
        return change, job

    def discard(self, db: Session, change: ChangeRequest) -> ChangeRequest:
        if change.status not in ("proposed", "unclear", "queued"):
            raise GenerationConflictError(f"This change can't be discarded (it is {change.status}).")
        change.status, change.queued_action = "discarded", None
        db.commit()
        return change

    def undo(self, db: Session, project: Project, change: ChangeRequest) -> tuple[ChangeRequest, Job | None]:
        """Undo any applied change.

        The latest change is undone exactly: the documents it replaced come back as new versions. An older
        one is reversed by a new change the router plans against the game as it is now, so later changes stay.
        """
        if change.status != "applied":
            raise GenerationConflictError(f"Only an applied change can be undone (this one is {change.status}).")
        if self._is_latest(db, project, change):
            self._restore(db, project, change)
            db.commit()
            return change, None
        pending = db.scalar(
            select(ChangeRequest).where(
                ChangeRequest.revert_of == change.id,
                ChangeRequest.status.in_(("queued", "planning", "proposed", "applying")),
            )
        )
        if pending is not None:
            raise GenerationConflictError("This change is already being undone.")
        revert = ChangeRequest(
            project_id=project.id,
            request=f"Undo: {change.request}"[:2000],
            status="queued",
            queued_action="plan",
            auto_apply=True,
            revert_of=change.id,
        )
        db.add(revert)
        db.flush()
        job = self._begin(db, project, revert)
        db.commit()
        return revert, job

    # ---------- queue ----------

    def busy(self, db: Session, project_id: uuid.UUID) -> bool:
        run = generation_service.latest_run(db, project_id)
        return run is not None and run.status in RUN_ACTIVE

    def _begin(self, db: Session, project: Project, change: ChangeRequest) -> Job | None:
        """Start the step a queued change needs now, or leave it queued while another run is busy."""
        if self.busy(db, project.id):
            return None
        if change.queued_action == "apply" and self._stale(db, project, change):
            # The game moved on since this plan: plan it again against the current game, then apply.
            change.queued_action, change.auto_apply = "plan", True
        action, change.queued_action = change.queued_action, None
        if action == "plan":
            change.plan = None
            run = generation_service._start(db, project, "change_plan", PLAN_TASKS, None)
            change.plan_run_id, change.status = run.id, "planning"
            return partial(run_plan_sync, run.id)
        run = generation_service._start(db, project, "change", apply_tasks(change.plan), None)
        change.apply_run_id, change.status = run.id, "applying"
        return partial(run_apply_sync, run.id)

    def dispatch(self, db: Session, project_id: uuid.UUID) -> Job | None:
        """Start the oldest queued change of a project, if nothing else is running."""
        if self.busy(db, project_id):
            return None
        change = db.scalar(
            select(ChangeRequest)
            .where(ChangeRequest.project_id == project_id, ChangeRequest.status == "queued")
            .order_by(ChangeRequest.created_at)
        )
        if change is None:
            return None
        try:
            job = self._begin(db, db.get(Project, project_id), change)
        except (LLMUnavailableError, GenerationConflictError) as error:
            change.status, change.queued_action, change.error = "failed", None, str(error)
            job = None
        db.commit()
        return job

    def dispatch_after(self, run_id: uuid.UUID) -> None:
        """After-run hook: a run just ended, so the next queued change can start (in this worker thread)."""
        with db_session.SessionLocal() as db:
            run = db.get(GenerationRun, run_id)
            job = self.dispatch(db, run.project_id) if run is not None else None
        if job is not None:
            job()

    # ---------- helpers ----------

    def _current_versions(self, db: Session, project_id: uuid.UUID) -> dict[str, int]:
        docs = {kind: generation_service.latest_document(db, project_id, kind) for kind in KINDS}
        return {kind: doc.version for kind, doc in docs.items() if doc is not None}

    def _stale(self, db: Session, project: Project, change: ChangeRequest) -> bool:
        return (change.base_versions or {}) != self._current_versions(db, project.id)

    def _is_latest(self, db: Session, project: Project, change: ChangeRequest) -> bool:
        """True if nothing changed the game after this change (so it can be restored exactly)."""
        current = self._current_versions(db, project.id)
        if any(current.get(kind) != version for kind, version in (change.new_versions or {}).items()):
            return False
        if not (change.result or {}).get("project"):
            return True
        # Project settings have no versions: exact only if no later change touched them too.
        later = db.scalars(
            select(ChangeRequest).where(
                ChangeRequest.project_id == project.id,
                ChangeRequest.status == "applied",
                ChangeRequest.created_at > change.created_at,
            )
        )
        return not any((c.result or {}).get("project") for c in later)

    def _restore(self, db: Session, project: Project, change: ChangeRequest) -> None:
        for kind in change.new_versions or {}:
            base_version = (change.base_versions or {}).get(kind)
            base = db.scalar(
                select(DesignDocument).where(
                    DesignDocument.project_id == project.id,
                    DesignDocument.kind == kind,
                    DesignDocument.version == base_version,
                )
            )
            if base is None:
                continue
            latest = generation_service.latest_document(db, project.id, kind)
            db.add(
                DesignDocument(project_id=project.id, run_id=None, kind=kind, version=latest.version + 1, content=base.content)
            )
        before = (change.result or {}).get("project_before")
        if before:
            for name, value in before.items():
                setattr(project, name, GameEngine(value) if name == "game_engine" else Platform(value) if name == "platform" else value)
        change.status = "undone"
        if change.revert_of:
            original = db.get(ChangeRequest, change.revert_of)
            if original is not None and original.status == "reverted":
                original.status = "applied"

    def _reconcile(self, db: Session, project_id: uuid.UUID) -> None:
        """Fail changes whose run ended without them (e.g. a restart); restart a stalled queue."""
        stuck = db.scalars(
            select(ChangeRequest).where(ChangeRequest.project_id == project_id, ChangeRequest.status.in_(CHANGE_ACTIVE))
        ).all()
        if stuck:
            run = generation_service.latest_run(db, project_id)  # marks interrupted runs as failed
            for change in stuck:
                run_id = change.plan_run_id if change.status == "planning" else change.apply_run_id
                if run is None or run.id != run_id or run.status == "failed":
                    change.status = "failed"
                    change.error = change.error or (run.error if run is not None and run.id == run_id else "Interrupted.")
            db.commit()
        job = self.dispatch(db, project_id)
        if job is not None:
            threading.Thread(target=job, daemon=True).start()


change_service = ChangeService()
AFTER_RUN.append(change_service.dispatch_after)
