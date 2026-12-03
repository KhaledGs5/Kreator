import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.art.pipeline import TASK_PLAN as ART_TASK_PLAN
from app.agents.build.pipeline import TASK_PLAN as BUILD_TASK_PLAN
from app.agents.code import project as game_project
from app.agents.code.godot import engine_version, find_godot
from app.agents.code.pipeline import task_plan as code_task_plan
from app.agents.testing.pipeline import TASK_PLAN as TEST_TASK_PLAN
from app.agents.design.pipeline import TASK_PLAN as DESIGN_TASK_PLAN
from app.agents.gdd.pipeline import TASK_PLAN as GDD_TASK_PLAN
from app.agents.runtime import ACTIVE_RUNS
from app.llm.router import LLMUnavailableError, router
from app.models.generation import RUN_ACTIVE, AgentTask, DesignDocument, GenerationRun
from app.models.project import GameEngine, Project, ProjectStatus


class GenerationConflictError(Exception):
    """A run can't start right now (one is already running, or a prerequisite is missing)."""


class GenerationService:
    """Starts and inspects agent runs. The workflows themselves live in app/agents."""

    def latest_run(self, db: Session, project_id: uuid.UUID) -> GenerationRun | None:
        run = db.scalar(
            select(GenerationRun)
            .where(GenerationRun.project_id == project_id)
            .order_by(GenerationRun.number.desc())
            .limit(1)
        )
        if run is not None:
            self._reconcile(db, run)
        return run

    def latest_document(self, db: Session, project_id: uuid.UUID, kind: str) -> DesignDocument | None:
        return db.scalar(
            select(DesignDocument)
            .where(DesignDocument.project_id == project_id, DesignDocument.kind == kind)
            .order_by(DesignDocument.version.desc())
            .limit(1)
        )

    def current_game_files(self, db: Session, project: Project) -> dict[str, str] | None:
        """The game as it stands now: the latest agent-written scripts with the latest art and the
        current framework (a code document's saved files are only a snapshot from when it ran)."""
        gdd = self.latest_document(db, project.id, "gdd")
        world = self.latest_document(db, project.id, "world")
        code = self.latest_document(db, project.id, "code")
        if gdd is None or world is None or code is None:
            return None
        art = self.latest_document(db, project.id, "art")
        scripts = {path: code.content["files"][path] for path in code.content["generated_files"]}
        return game_project.assemble(
            gdd.content, world.content, scripts, engine_version(), art.content if art else None
        )

    def start_gdd(self, db: Session, project: Project) -> GenerationRun:
        return self._start(db, project, "gdd", GDD_TASK_PLAN, ProjectStatus.planning)

    def start_design(self, db: Session, project: Project) -> GenerationRun:
        if self.latest_document(db, project.id, "gdd") is None:
            raise GenerationConflictError("Generate the game design document first.")
        return self._start(db, project, "design", DESIGN_TASK_PLAN, ProjectStatus.designing)

    def start_code(self, db: Session, project: Project) -> GenerationRun:
        if project.game_engine != GameEngine.godot:
            raise GenerationConflictError(
                "Kreator generates Godot projects for now. Edit the game and switch its engine to Godot to continue."
            )
        world = self.latest_document(db, project.id, "world")
        if self.latest_document(db, project.id, "gdd") is None or world is None:
            raise GenerationConflictError("Design the world and characters first.")
        return self._start(db, project, "code", code_task_plan(world.content), ProjectStatus.generating)

    def start_test(self, db: Session, project: Project) -> GenerationRun:
        if self.latest_document(db, project.id, "code") is None:
            raise GenerationConflictError("Generate the game code first.")
        if find_godot() is None:
            raise GenerationConflictError("Play-testing needs Godot. Install it or set GODOT_PATH.")
        return self._start(db, project, "test", TEST_TASK_PLAN, ProjectStatus.testing)

    def start_art(self, db: Session, project: Project) -> GenerationRun:
        if self.latest_document(db, project.id, "world") is None:
            raise GenerationConflictError("Design the world and characters first.")
        if find_godot() is None:
            raise GenerationConflictError("Art needs Godot to render and check the drawings. Install it or set GODOT_PATH.")
        return self._start(db, project, "art", ART_TASK_PLAN, None)

    def start_build(self, db: Session, project: Project) -> GenerationRun:
        if self.latest_document(db, project.id, "code") is None:
            raise GenerationConflictError("Generate the game code first.")
        if find_godot() is None:
            raise GenerationConflictError("Building needs the Godot runtime. Install it or set GODOT_PATH.")
        return self._start(db, project, "build", BUILD_TASK_PLAN, ProjectStatus.building)

    def _start(
        self,
        db: Session,
        project: Project,
        kind: str,
        plan: list[tuple[str, str, str, str]],
        status: ProjectStatus | None,
    ) -> GenerationRun:
        if not router.is_configured():
            raise LLMUnavailableError("No LLM provider API key is configured. Add GROQ_API_KEY or GEMINI_API_KEY to .env.")

        latest = self.latest_run(db, project.id)
        if latest is not None and latest.status in RUN_ACTIVE:
            raise GenerationConflictError("A generation run is already in progress for this project.")

        run = GenerationRun(
            project_id=project.id,
            number=(latest.number + 1) if latest else 1,
            kind=kind,
            status="queued",
            tasks=[
                AgentTask(key=key, label=label, agent=agent, phase=phase, position=i, status="pending", attempts=0, tokens=0)
                for i, (key, label, agent, phase) in enumerate(plan)
            ],
        )
        db.add(run)
        if status is not None:
            project.status = status
        db.commit()
        db.refresh(run)
        ACTIVE_RUNS.add(run.id)
        return run

    def _reconcile(self, db: Session, run: GenerationRun) -> None:
        """Mark a run as failed if it claims to be active but nothing is executing it."""
        if run.status not in RUN_ACTIVE or run.id in ACTIVE_RUNS:
            return
        run.status = "failed"
        run.error = "Interrupted: the server stopped while this run was in progress."
        run.finished_at = datetime.now(timezone.utc)
        for task in run.tasks:
            if task.status in ("pending", "running"):
                task.status = "skipped"
        project = db.get(Project, run.project_id)
        if project is not None and project.status in (
            ProjectStatus.planning,
            ProjectStatus.designing,
            ProjectStatus.generating,
            ProjectStatus.testing,
            ProjectStatus.building,
        ):
            project.status = ProjectStatus.failed
        db.commit()


generation_service = GenerationService()
