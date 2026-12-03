import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class AgentTaskResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    key: str
    label: str
    agent: str
    phase: str
    position: int
    status: str
    provider: str | None
    model: str | None
    attempts: int
    tokens: int
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None


class GenerationRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    number: int
    kind: str
    status: str
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    tasks: list[AgentTaskResponse]


class DesignDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID | None
    kind: str
    version: int
    content: dict[str, Any]
    created_at: datetime
