"""add community join requests

Revision ID: q46ca3b4c5dd
Revises: p35b92a3b4cc
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "q46ca3b4c5dd"
down_revision = "p35b92a3b4cc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "community_join_request",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("community_id", sa.Uuid(), sa.ForeignKey("community.id"), nullable=False),
        sa.Column("invite_id", sa.Uuid(), sa.ForeignKey("community_invite.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("user.id")),
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("updated_at", stamp, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("community_id", "user_id"),
    )
    for field in ("community_id", "invite_id", "user_id", "status"):
        op.create_index(f"ix_community_join_request_{field}", "community_join_request", [field])


def downgrade() -> None:
    op.drop_table("community_join_request")
