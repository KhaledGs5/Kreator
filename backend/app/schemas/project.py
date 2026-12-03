import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.project import GameEngine, Platform, ProjectStatus


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=10)
    genre: str = Field(min_length=1, max_length=50)
    game_engine: GameEngine
    platform: Platform


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, min_length=10)
    genre: str | None = Field(default=None, min_length=1, max_length=50)
    game_engine: GameEngine | None = None
    platform: Platform | None = None


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    genre: str
    game_engine: GameEngine
    platform: Platform
    status: ProjectStatus
    autopilot: bool = False
    autopilot_note: str | None = None
    created_at: datetime
    updated_at: datetime


class ProjectList(BaseModel):
    items: list[ProjectResponse]
    total: int
