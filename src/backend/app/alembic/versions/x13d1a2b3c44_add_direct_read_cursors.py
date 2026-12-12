"""track per-user direct message read positions

Revision ID: x13d1a2b3c44
Revises: w02c091a2b33
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "x13d1a2b3c44"
down_revision = "w02c091a2b33"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "direct_read_cursor",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("conversation_id", sa.Uuid(), sa.ForeignKey("direct_conversation.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("last_read_seq", sa.Integer(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.UniqueConstraint("conversation_id", "user_id"),
    )
    op.create_index("ix_direct_read_cursor_conversation_id", "direct_read_cursor", ["conversation_id"])
    op.create_index("ix_direct_read_cursor_user_id", "direct_read_cursor", ["user_id"])


def downgrade() -> None:
    op.drop_table("direct_read_cursor")
