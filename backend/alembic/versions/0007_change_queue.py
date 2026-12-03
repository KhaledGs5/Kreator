"""change queue, auto-apply and reverts

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-30
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, None] = "0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("change_requests", sa.Column("queued_action", sa.String(10)))
    op.add_column("change_requests", sa.Column("auto_apply", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("change_requests", sa.Column("revert_of", sa.Uuid()))


def downgrade() -> None:
    op.drop_column("change_requests", "revert_of")
    op.drop_column("change_requests", "auto_apply")
    op.drop_column("change_requests", "queued_action")
