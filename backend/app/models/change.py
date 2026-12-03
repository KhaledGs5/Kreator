import uuid
from typing import Any

from sqlalchemy import Boolean, ForeignKey, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin
from app.models.generation import JsonType

# (queued →) planning → proposed → (queued →) applying → applied → undone / reverted
#                     ↘ unclear / discarded              ↘ failed (nothing saved)
CHANGE_ACTIVE = ("planning", "applying")


class ChangeRequest(TimestampMixin, Base):
    """A change the user asked for in plain words, routed to the agents that own each part."""

    __tablename__ = "change_requests"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    request: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planning")
    plan: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    result: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    error: Mapped[str | None] = mapped_column(Text)
    plan_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    apply_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    # Document versions the plan was made against ({"gdd": 3, "world": 1, ...}) and the ones it produced.
    base_versions: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    new_versions: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    # Queueing: while another run is busy, a change waits with the step it needs next ("plan" or "apply").
    queued_action: Mapped[str | None] = mapped_column(String(10))
    # Apply as soon as the plan is ready (used when a plan went stale and was made again).
    auto_apply: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Set on a change that reverses an earlier one.
    revert_of: Mapped[uuid.UUID | None] = mapped_column(Uuid)
