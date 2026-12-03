import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.project import Project
from app.services.project_service import project_service

DbSession = Annotated[Session, Depends(get_db)]


def get_project_or_404(project_id: uuid.UUID, db: DbSession) -> Project:
    project = project_service.get_project(db, project_id)
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")
    return project


ProjectDep = Annotated[Project, Depends(get_project_or_404)]
