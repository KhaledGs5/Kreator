import enum
import uuid

from sqlalchemy import Boolean, Enum, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class GameEngine(str, enum.Enum):
    godot = "godot"
    unity = "unity"
    unreal = "unreal"


class Platform(str, enum.Enum):
    web = "web"
    desktop = "desktop"
    mobile = "mobile"


class ProjectStatus(str, enum.Enum):
    """Lifecycle of a game project as it moves through the agent pipeline."""

    created = "created"
    planning = "planning"
    planned = "planned"  # game design document is ready
    designing = "designing"
    designed = "designed"  # world, levels and characters are ready
    generating = "generating"
    generated = "generated"  # a Godot project has been generated and checked
    testing = "testing"
    tested = "tested"  # play-tested and balanced
    building = "building"
    completed = "completed"
    failed = "failed"


class Project(TimestampMixin, Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    genre: Mapped[str] = mapped_column(String(50), nullable=False)
    game_engine: Mapped[GameEngine] = mapped_column(
        Enum(GameEngine, name="game_engine"), nullable=False
    )
    platform: Mapped[Platform] = mapped_column(
        Enum(Platform, name="platform"), nullable=False
    )
    status: Mapped[ProjectStatus] = mapped_column(
        Enum(ProjectStatus, name="project_status"),
        nullable=False,
        default=ProjectStatus.created,
    )
    # Autopilot: every step starts by itself until the game is released (see autopilot_service).
    autopilot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    autopilot_note: Mapped[str | None] = mapped_column(Text)
