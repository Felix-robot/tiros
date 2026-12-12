"""bind uploaded media to community and direct messages

Revision ID: t79fd6e7f800
Revises: s68ec5d6e7ff
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "t79fd6e7f800"
down_revision = "s68ec5d6e7ff"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "message_attachment",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("media_id", sa.Uuid(), sa.ForeignKey("media_object.id"), nullable=False),
        sa.Column("community_message_id", sa.Uuid(), sa.ForeignKey("community_message.id")),
        sa.Column("direct_message_id", sa.Uuid(), sa.ForeignKey("direct_message.id")),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.CheckConstraint(
            "(community_message_id IS NOT NULL) <> (direct_message_id IS NOT NULL)",
            name="ck_message_attachment_one_target",
        ),
        sa.UniqueConstraint("media_id"),
        sa.UniqueConstraint("community_message_id", "position"),
        sa.UniqueConstraint("direct_message_id", "position"),
    )
    for field in ("media_id", "community_message_id", "direct_message_id"):
        op.create_index(f"ix_message_attachment_{field}", "message_attachment", [field])


def downgrade() -> None:
    op.drop_table("message_attachment")
