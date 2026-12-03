"""create projects table

Revision ID: 0001
Revises:
Create Date: 2026-11-24
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

game_engine = sa.Enum("godot", "unity", "unreal", name="game_engine")
platform = sa.Enum("web", "desktop", "mobile", name="platform")
project_status = sa.Enum(
    "created", "planning", "designing", "generating",
    "testing", "building", "completed", "failed",
    name="project_status",
)


def upgrade() -> None:
    op.create_table(
        "projects",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("genre", sa.String(50), nullable=False),
        sa.Column("game_engine", game_engine, nullable=False),
        sa.Column("platform", platform, nullable=False),
        sa.Column("status", project_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("projects")
    project_status.drop(op.get_bind(), checkfirst=True)
    platform.drop(op.get_bind(), checkfirst=True)
    game_engine.drop(op.get_bind(), checkfirst=True)
