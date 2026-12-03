from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import DbSession, ProjectDep
from app.schemas.project import ProjectCreate, ProjectList, ProjectResponse, ProjectUpdate
from app.services.project_service import project_service

router = APIRouter()


@router.post(
    "/projects",
    response_model=ProjectResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_project(project: ProjectCreate, db: DbSession):
    return project_service.create_project(db, project)


@router.get("/projects", response_model=ProjectList)
def list_projects(
    db: DbSession,
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    items, total = project_service.list_projects(db, skip=skip, limit=limit)
    return ProjectList(items=items, total=total)


@router.get("/projects/{project_id}", response_model=ProjectResponse)
def get_project(project: ProjectDep):
    return project


@router.patch("/projects/{project_id}", response_model=ProjectResponse)
def update_project(project: ProjectDep, data: ProjectUpdate, db: DbSession):
    return project_service.update_project(db, project, data)


@router.delete("/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project: ProjectDep, db: DbSession):
    project_service.delete_project(db, project)
