import io
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.agents.art.pipeline import run_art_pipeline_sync
from app.agents.build.pipeline import run_build_pipeline_sync
from app.agents.code.godot import launch
from app.agents.code.pipeline import run_code_pipeline_sync
from app.agents.code import stage
from app.agents.code.project import write_project
from app.agents.design.pipeline import run_design_pipeline_sync
from app.agents.gdd.pipeline import run_gdd_pipeline_sync
from app.agents.testing.pipeline import run_test_pipeline_sync
from app.api.deps import DbSession, ProjectDep
from app.llm.router import LLMUnavailableError
from app.models.generation import GenerationRun
from app.models.project import Project
from app.schemas.generation import DesignDocumentResponse, GenerationRunResponse
from app.services.generation_service import GenerationConflictError, generation_service

router = APIRouter()


def _start(start: Callable[[], GenerationRun]) -> GenerationRun:
    try:
        return start()
    except LLMUnavailableError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    except GenerationConflictError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@router.post(
    "/projects/{project_id}/generate",
    response_model=GenerationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_generation(project: ProjectDep, db: DbSession, background_tasks: BackgroundTasks):
    """Start the agent team writing a Game Design Document. Poll the latest run for progress."""
    run = _start(lambda: generation_service.start_gdd(db, project))
    background_tasks.add_task(run_gdd_pipeline_sync, run.id)
    return run


@router.post(
    "/projects/{project_id}/design",
    response_model=GenerationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_design(project: ProjectDep, db: DbSession, background_tasks: BackgroundTasks):
    """Start the agent team designing levels and characters from the latest GDD."""
    run = _start(lambda: generation_service.start_design(db, project))
    background_tasks.add_task(run_design_pipeline_sync, run.id)
    return run


@router.post(
    "/projects/{project_id}/code",
    response_model=GenerationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_code(project: ProjectDep, db: DbSession, background_tasks: BackgroundTasks):
    """Start the code agents building a playable Godot project from the GDD and world design."""
    run = _start(lambda: generation_service.start_code(db, project))
    background_tasks.add_task(run_code_pipeline_sync, run.id)
    return run


def _code_document(project: Project, db: Session):
    document = generation_service.latest_document(db, project.id, "code")
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No generated code yet")
    return document


@router.get("/projects/{project_id}/code", response_model=DesignDocumentResponse)
def get_code(project: ProjectDep, db: DbSession):
    return _code_document(project, db)


@router.get("/projects/{project_id}/code/download")
def download_code(project: ProjectDep, db: DbSession):
    """The current Godot project (latest scripts, art and framework) as a zip file."""
    document = _code_document(project, db)
    folder = Path(document.content.get("output_dir", "game")).name
    files = generation_service.current_game_files(db, project) or document.content["files"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(f"{folder}/{path}", content)
        for path, source in stage.binary_files(files).items():
            archive.write(source, f"{folder}/{path}")
    return Response(
        buffer.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{folder}-v{document.version}.zip"'},
    )


class LaunchRequest(BaseModel):
    mode: Literal["play", "editor"] = "play"


@router.post("/projects/{project_id}/code/launch")
def launch_code(project: ProjectDep, db: DbSession, request: LaunchRequest):
    """Open the current game (latest scripts, art and framework) in Godot on this machine."""
    document = _code_document(project, db)
    directory = Path(document.content["output_dir"])
    write_project(generation_service.current_game_files(db, project) or document.content["files"], directory)
    try:
        launch(directory, editor=request.mode == "editor")
    except FileNotFoundError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    return {"launched": True, "mode": request.mode, "path": str(directory)}


@router.post(
    "/projects/{project_id}/art",
    response_model=GenerationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_art(project: ProjectDep, db: DbSession, background_tasks: BackgroundTasks):
    """Start the art team: direction, parallel artists, a vision critic, then an art pack."""
    run = _start(lambda: generation_service.start_art(db, project))
    background_tasks.add_task(run_art_pipeline_sync, run.id)
    return run


@router.get("/projects/{project_id}/art", response_model=DesignDocumentResponse)
def get_art(project: ProjectDep, db: DbSession):
    document = generation_service.latest_document(db, project.id, "art")
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No art yet")
    return document


@router.post(
    "/projects/{project_id}/test",
    response_model=GenerationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_test(project: ProjectDep, db: DbSession, background_tasks: BackgroundTasks):
    """Play-test every level with a bot, analyse the results and apply balance fixes."""
    run = _start(lambda: generation_service.start_test(db, project))
    background_tasks.add_task(run_test_pipeline_sync, run.id)
    return run


@router.get("/projects/{project_id}/test", response_model=DesignDocumentResponse)
def get_test_report(project: ProjectDep, db: DbSession):
    document = generation_service.latest_document(db, project.id, "test")
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No play-test yet")
    return document


@router.post(
    "/projects/{project_id}/build",
    response_model=GenerationRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def start_build(project: ProjectDep, db: DbSession, background_tasks: BackgroundTasks):
    """Write the store page and package a portable Windows build."""
    run = _start(lambda: generation_service.start_build(db, project))
    background_tasks.add_task(run_build_pipeline_sync, run.id)
    return run


def _build_document(project: Project, db: Session):
    document = generation_service.latest_document(db, project.id, "build")
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No build yet")
    return document


@router.get("/projects/{project_id}/build", response_model=DesignDocumentResponse)
def get_build(project: ProjectDep, db: DbSession):
    return _build_document(project, db)


@router.get("/projects/{project_id}/build/download")
def download_build(project: ProjectDep, db: DbSession):
    """The portable Windows build (game + Godot runtime + Play.bat)."""
    bundle = _build_document(project, db).content["bundle"]
    path = Path(bundle["path"])
    if not path.exists():
        raise HTTPException(status.HTTP_410_GONE, "The build file is gone; build the game again.")
    return FileResponse(path, media_type="application/zip", filename=bundle["file"])


@router.get("/projects/{project_id}/runs/latest", response_model=GenerationRunResponse)
def get_latest_run(project: ProjectDep, db: DbSession):
    run = generation_service.latest_run(db, project.id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No generation runs yet")
    return run


@router.get("/projects/{project_id}/gdd", response_model=DesignDocumentResponse)
def get_design_document(project: ProjectDep, db: DbSession):
    document = generation_service.latest_document(db, project.id, "gdd")
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No design document yet")
    return document


@router.get("/projects/{project_id}/world", response_model=DesignDocumentResponse)
def get_world(project: ProjectDep, db: DbSession):
    document = generation_service.latest_document(db, project.id, "world")
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No world design yet")
    return document


@router.get("/projects/{project_id}/build/trailer")
def download_trailer(project: ProjectDep, db: DbSession):
    """The release's gameplay trailer (MP4)."""
    from fastapi.responses import FileResponse

    document = generation_service.latest_document(db, project.id, "build")
    info = (document.content.get("trailer") or {}) if document else {}
    path = Path(info.get("path", "")) if info else None
    if path is None or not path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This release has no trailer yet.")
    return FileResponse(path, media_type="video/mp4", filename=path.name)


class AutopilotResponse(BaseModel):
    autopilot: bool
    note: str | None
    done: int
    total: int
    next: str | None


def _autopilot_state(db, project) -> AutopilotResponse:
    from app.services.autopilot_service import autopilot_service

    return AutopilotResponse(autopilot=project.autopilot, note=project.autopilot_note, **autopilot_service.progress(db, project))


@router.post("/projects/{project_id}/autopilot", response_model=AutopilotResponse, status_code=status.HTTP_202_ACCEPTED)
def start_autopilot(project: ProjectDep, db: DbSession, background_tasks: BackgroundTasks):
    """Build the rest of the game by itself: every missing step, one after another, through the release."""
    from app.services.autopilot_service import autopilot_service

    job = _start(lambda: autopilot_service.start(db, project))
    if job is not None:
        background_tasks.add_task(job)
    return _autopilot_state(db, project)


@router.get("/projects/{project_id}/autopilot", response_model=AutopilotResponse)
def get_autopilot(project: ProjectDep, db: DbSession):
    return _autopilot_state(db, project)


@router.post("/projects/{project_id}/autopilot/stop", response_model=AutopilotResponse)
def stop_autopilot(project: ProjectDep, db: DbSession):
    from app.services.autopilot_service import autopilot_service

    autopilot_service.stop(db, project)
    return _autopilot_state(db, project)
