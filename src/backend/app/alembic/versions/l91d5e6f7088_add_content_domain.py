"""add channels, posts, comments and reactions

Revision ID: l91d5e6f7088
Revises: k80c4d5e6f77
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "l91d5e6f7088"
down_revision = "k80c4d5e6f77"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "content_channel",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.String(500), nullable=False),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
    )
    op.create_index("ix_content_channel_slug", "content_channel", ["slug"], unique=True)
    op.create_table(
        "content_channel_membership",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("content_channel.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.UniqueConstraint("channel_id", "user_id"),
    )
    op.create_index("ix_content_channel_membership_channel_id", "content_channel_membership", ["channel_id"])
    op.create_index("ix_content_channel_membership_user_id", "content_channel_membership", ["user_id"])
    op.create_table(
        "content_post",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("author_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("client_post_id", sa.Uuid(), nullable=False),
        sa.Column("channel_id", sa.Uuid(), sa.ForeignKey("content_channel.id")),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("visibility", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("updated_at", stamp, nullable=False),
        sa.UniqueConstraint("author_id", "client_post_id"),
    )
    op.create_index("ix_content_post_author_id", "content_post", ["author_id"])
    op.create_index("ix_content_post_channel_id", "content_post", ["channel_id"])
    op.create_index("ix_content_post_feed", "content_post", ["created_at", "id"])
    op.create_table(
        "content_comment",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("post_id", sa.Uuid(), sa.ForeignKey("content_post.id"), nullable=False),
        sa.Column("author_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("client_comment_id", sa.Uuid(), nullable=False),
        sa.Column("parent_id", sa.Uuid(), sa.ForeignKey("content_comment.id")),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.UniqueConstraint("post_id", "author_id", "client_comment_id"),
    )
    op.create_index("ix_content_comment_post_id", "content_comment", ["post_id"])
    op.create_index("ix_content_comment_author_id", "content_comment", ["author_id"])
    for name in ("content_post_reaction", "content_post_bookmark"):
        op.create_table(
            name,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("post_id", sa.Uuid(), sa.ForeignKey("content_post.id"), nullable=False),
            sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
            sa.UniqueConstraint("post_id", "user_id"),
        )
        op.create_index(f"ix_{name}_post_id", name, ["post_id"])
        op.create_index(f"ix_{name}_user_id", name, ["user_id"])
    op.create_table(
        "content_post_topic",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("post_id", sa.Uuid(), sa.ForeignKey("content_post.id"), nullable=False),
        sa.Column("slug", sa.String(40), nullable=False),
        sa.UniqueConstraint("post_id", "slug"),
    )
    op.create_index("ix_content_post_topic_post_id", "content_post_topic", ["post_id"])
    op.create_index("ix_content_post_topic_slug", "content_post_topic", ["slug"])
    channels = sa.table(
        "content_channel",
        sa.column("id", sa.Uuid()),
        sa.column("slug", sa.String()),
        sa.column("name", sa.String()),
        sa.column("description", sa.String()),
        sa.column("category", sa.String()),
        sa.column("status", sa.String()),
        sa.column("created_at", stamp),
    )
    op.bulk_insert(channels, [
        {"id": uuid4(), "slug": slug, "name": name, "description": description,
         "category": "GENERAL", "status": "ACTIVE", "created_at": datetime.now(UTC)}
        for slug, name, description in (
            ("ai-builders", "AI Builders", "分享 AI 项目与寻找协作伙伴"),
            ("campus-life", "校园生活", "校园活动、搭子与日常交流"),
            ("projects", "项目合作", "展示项目和招募伙伴"),
            ("ideas", "灵感与讨论", "记录想法、交流经验"),
        )
    ])


def downgrade() -> None:
    op.drop_table("content_post_topic")
    for name in ("content_post_bookmark", "content_post_reaction", "content_comment", "content_post", "content_channel_membership", "content_channel"):
        op.drop_table(name)
