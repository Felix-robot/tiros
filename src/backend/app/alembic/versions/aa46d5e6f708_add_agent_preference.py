"""add per-user agent communication preference

Revision ID: aa46d5e6f708
Revises: z35f3c4d5e66
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlmodel.sql.sqltypes import UTCDateTime

revision = "aa46d5e6f708"
down_revision = "z35f3c4d5e66"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_preference",
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("user.id"), primary_key=True),
        sa.Column("communication_style", sa.String(length=600), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("updated_at", UTCDateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("agent_preference")
