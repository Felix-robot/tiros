"""add media upload reservations and post image bindings

Revision ID: o24a8192a3bb
Revises: n13f708192aa
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "o24a8192a3bb"
down_revision = "n13f708192aa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "media_object",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(80), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("upload_token_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", stamp, nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("uploaded_at", stamp),
    )
    op.create_index("ix_media_object_owner_id", "media_object", ["owner_id"])
    op.create_index("ix_media_object_status", "media_object", ["status"])
    op.create_table(
        "content_post_media",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("post_id", sa.Uuid(), sa.ForeignKey("content_post.id"), nullable=False),
        sa.Column("media_id", sa.Uuid(), sa.ForeignKey("media_object.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.UniqueConstraint("post_id", "media_id"),
        sa.UniqueConstraint("post_id", "position"),
        sa.UniqueConstraint("media_id"),
    )
    op.create_index("ix_content_post_media_post_id", "content_post_media", ["post_id"])
    op.create_index("ix_content_post_media_media_id", "content_post_media", ["media_id"])


def downgrade() -> None:
    op.drop_table("content_post_media")
    op.drop_table("media_object")
