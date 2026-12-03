"""document kinds and the 'designed' project status

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-25
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TYPE project_status ADD VALUE IF NOT EXISTS 'designed' AFTER 'designing'")
    op.add_column(
        "design_documents",
        sa.Column("kind", sa.String(30), nullable=False, server_default="gdd"),
    )
    op.create_index("ix_design_documents_project_kind", "design_documents", ["project_id", "kind"])


def downgrade() -> None:
    op.drop_index("ix_design_documents_project_kind", table_name="design_documents")
    op.drop_column("design_documents", "kind")
    # PostgreSQL can't drop a single enum value; 'designed' stays on project_status.
