"""stickers: users' saved stickers and user stickers sent in messages

Revision ID: stk7a1b2c3d4
Revises: dmshare0c1a2
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "stk7a1b2c3d4"
down_revision = "dmshare0c1a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_sticker",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["media_id"], ["media_object.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "media_id"),
    )
    op.create_index("ix_user_sticker_user_id", "user_sticker", ["user_id"])
    op.create_index("ix_user_sticker_media_id", "user_sticker", ["media_id"])
    op.create_index("ix_user_sticker_user_position", "user_sticker", ["user_id", "position"])
    op.create_table(
        "message_sticker",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=False),
        sa.Column("community_message_id", sa.Uuid(), nullable=True),
        sa.Column("direct_message_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.CheckConstraint("(community_message_id IS NOT NULL) <> (direct_message_id IS NOT NULL)",
                           name="ck_message_sticker_one_target"),
        sa.ForeignKeyConstraint(["media_id"], ["media_object.id"]),
        sa.ForeignKeyConstraint(["community_message_id"], ["community_message.id"]),
        sa.ForeignKeyConstraint(["direct_message_id"], ["direct_message.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_message_sticker_media_id", "message_sticker", ["media_id"])
    op.create_index("ix_message_sticker_community_message_id", "message_sticker", ["community_message_id"],
                    unique=True)
    op.create_index("ix_message_sticker_direct_message_id", "message_sticker", ["direct_message_id"], unique=True)


def downgrade() -> None:
    op.drop_table("message_sticker")
    op.drop_table("user_sticker")
