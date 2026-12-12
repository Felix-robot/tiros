"""add consensual contacts to existing direct conversations

Revision ID: r57db4c5d6ee
Revises: q46ca3b4c5dd
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "r57db4c5d6ee"
down_revision = "q46ca3b4c5dd"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "contact_relation",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_low_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("user_high_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("requester_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("updated_at", stamp, nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("user_low_id", "user_high_id"),
    )
    for field in ("user_low_id", "user_high_id", "requester_id", "recipient_id", "status"):
        op.create_index(f"ix_contact_relation_{field}", "contact_relation", [field])
    op.alter_column("direct_conversation", "connection_id", nullable=True)
    op.add_column("direct_conversation", sa.Column(
        "contact_id", sa.Uuid(), sa.ForeignKey("contact_relation.id"), nullable=True,
    ))
    op.create_index("ix_direct_conversation_contact_id", "direct_conversation", ["contact_id"], unique=True)
    op.create_check_constraint(
        "ck_direct_conversation_one_source", "direct_conversation",
        "(connection_id IS NOT NULL) <> (contact_id IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_direct_conversation_one_source", "direct_conversation", type_="check")
    op.drop_index("ix_direct_conversation_contact_id", table_name="direct_conversation")
    op.drop_column("direct_conversation", "contact_id")
    op.alter_column("direct_conversation", "connection_id", nullable=False)
    op.drop_table("contact_relation")
