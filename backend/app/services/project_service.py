import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.project import Project
from app.schemas.project import ProjectCreate, ProjectUpdate


class ProjectService:
    """Business logic for game projects. Routes call this; later it will
    also coordinate the agent pipeline."""

    def create_project(self, db: Session, data: ProjectCreate) -> Project:
        project = Project(**data.model_dump())
        db.add(project)
        db.commit()
        db.refresh(project)
        return project

    def get_project(self, db: Session, project_id: uuid.UUID) -> Project | None:
        return db.get(Project, project_id)

    def list_projects(
        self, db: Session, skip: int = 0, limit: int = 50
    ) -> tuple[list[Project], int]:
        total = db.scalar(select(func.count()).select_from(Project)) or 0
        items = db.scalars(
            select(Project).order_by(Project.created_at.desc()).offset(skip).limit(limit)
        ).all()
        return list(items), total

    def update_project(
        self, db: Session, project: Project, data: ProjectUpdate
    ) -> Project:
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(project, field, value)
        db.commit()
        db.refresh(project)
        return project

    def delete_project(self, db: Session, project: Project) -> None:
        db.delete(project)
        db.commit()


project_service = ProjectService()
