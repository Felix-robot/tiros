"""stickers in posts and comments: content_json on posts / comments, content_sticker links for user stickers

Revision ID: pstk1a2b3c4d
Revises: gid1a2b3c4d5
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "pstk1a2b3c4d"
down_revision = "gid1a2b3c4d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("content_post", sa.Column("content_json", sa.JSON(), nullable=True))
    op.add_column("content_comment", sa.Column("content_json", sa.JSON(), nullable=True))
    op.create_table(
        "content_sticker",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=False),
        sa.Column("post_id", sa.Uuid(), nullable=True),
        sa.Column("comment_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.CheckConstraint("(post_id IS NOT NULL) <> (comment_id IS NOT NULL)", name="ck_content_sticker_one_target"),
        sa.ForeignKeyConstraint(["media_id"], ["media_object.id"]),
        sa.ForeignKeyConstraint(["post_id"], ["content_post.id"]),
        sa.ForeignKeyConstraint(["comment_id"], ["content_comment.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_content_sticker_media_id", "content_sticker", ["media_id"])
    op.create_index("ix_content_sticker_post_id", "content_sticker", ["post_id"])
    op.create_index("ix_content_sticker_comment_id", "content_sticker", ["comment_id"])


def downgrade() -> None:
    op.drop_index("ix_content_sticker_comment_id", table_name="content_sticker")
    op.drop_index("ix_content_sticker_post_id", table_name="content_sticker")
    op.drop_index("ix_content_sticker_media_id", table_name="content_sticker")
    op.drop_table("content_sticker")
    with op.batch_alter_table("content_comment") as batch:
        batch.drop_column("content_json")
    with op.batch_alter_table("content_post") as batch:
        batch.drop_column("content_json")
