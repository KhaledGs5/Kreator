import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import DbSession, ProjectDep
from app.llm.router import LLMUnavailableError
from app.services.change_service import change_service
from app.services.generation_service import GenerationConflictError

router = APIRouter()


class ChangeCreate(BaseModel):
    request: str = Field(min_length=3, max_length=2000)


class ChangeResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    request: str
    status: str
    plan: dict[str, Any] | None
    result: dict[str, Any] | None
    error: str | None
    plan_run_id: uuid.UUID | None
    apply_run_id: uuid.UUID | None
    base_versions: dict[str, Any] | None
    new_versions: dict[str, Any] | None
    queued_action: str | None
    auto_apply: bool
    revert_of: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


def _guard(action):
    try:
        return action()
    except LLMUnavailableError as error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(error)) from error
    except GenerationConflictError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


def _launch(result, background_tasks: BackgroundTasks):
    """Start the change's run after the response, unless it waits in the queue."""
    change, job = result
    if job is not None:
        background_tasks.add_task(job)
    return change


def _find(project, db, change_id: uuid.UUID):
    change = change_service.get(db, project.id, change_id)
    if change is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Change not found")
    return change


@router.post("/projects/{project_id}/changes", response_model=ChangeResponse, status_code=status.HTTP_202_ACCEPTED)
def plan_change(project: ProjectDep, db: DbSession, body: ChangeCreate, background_tasks: BackgroundTasks):
    """Ask for a change in plain words. The Change Router plans it (or it queues behind a running job);
    nothing changes until it's applied."""
    return _launch(_guard(lambda: change_service.plan(db, project, body.request)), background_tasks)


@router.get("/projects/{project_id}/changes", response_model=list[ChangeResponse])
def list_changes(project: ProjectDep, db: DbSession):
    return change_service.list(db, project.id)


@router.post("/projects/{project_id}/changes/{change_id}/apply", response_model=ChangeResponse, status_code=status.HTTP_202_ACCEPTED)
def apply_change(project: ProjectDep, db: DbSession, change_id: uuid.UUID, background_tasks: BackgroundTasks):
    """Send each planned task to the agent that owns that part, check the game, then save."""
    change = _find(project, db, change_id)
    return _launch(_guard(lambda: change_service.apply(db, project, change)), background_tasks)


class RepaintRequest(BaseModel):
    note: str = Field(default="", max_length=500)


@router.post("/projects/{project_id}/art/{asset_id}/repaint", response_model=ChangeResponse, status_code=status.HTTP_202_ACCEPTED)
def repaint_asset(project: ProjectDep, db: DbSession, asset_id: str, body: RepaintRequest, background_tasks: BackgroundTasks):
    """Make one art asset again (painted when the image model is available), with an optional note."""
    return _launch(_guard(lambda: change_service.repaint(db, project, asset_id, body.note)), background_tasks)


@router.post("/projects/{project_id}/changes/{change_id}/discard", response_model=ChangeResponse)
def discard_change(project: ProjectDep, db: DbSession, change_id: uuid.UUID):
    change = _find(project, db, change_id)
    return _guard(lambda: change_service.discard(db, change))


@router.post("/projects/{project_id}/changes/{change_id}/undo", response_model=ChangeResponse)
def undo_change(project: ProjectDep, db: DbSession, change_id: uuid.UUID, background_tasks: BackgroundTasks):
    """Undo any applied change: the latest exactly; an older one by a planned reversal (returned instead)."""
    change = _find(project, db, change_id)
    return _launch(_guard(lambda: change_service.undo(db, project, change)), background_tasks)
