"""autopilot: build a whole game without stopping between steps

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, None] = "0007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("projects", sa.Column("autopilot", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("projects", sa.Column("autopilot_note", sa.Text()))


def downgrade() -> None:
    op.drop_column("projects", "autopilot_note")
    op.drop_column("projects", "autopilot")
