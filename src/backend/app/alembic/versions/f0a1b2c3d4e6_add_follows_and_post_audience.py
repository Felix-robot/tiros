"""add follows (关注/互关), follow-list privacy and post audience lists

Revision ID: f0a1b2c3d4e6
Revises: l9b2c3d4e5f6
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "f0a1b2c3d4e6"
down_revision = "l9b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "user_follow",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("follower_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("followee_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.UniqueConstraint("follower_id", "followee_id"),
        sa.CheckConstraint(
            "follower_id <> followee_id", name="ck_user_follow_not_self"
        ),
    )
    op.create_index(
        "ix_user_follow_followee_created",
        "user_follow",
        ["followee_id", "created_at", "id"],
    )
    op.create_index(
        "ix_user_follow_follower_created",
        "user_follow",
        ["follower_id", "created_at", "id"],
    )
    op.create_table(
        "content_post_audience",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "post_id", sa.Uuid(), sa.ForeignKey("content_post.id"), nullable=False
        ),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.UniqueConstraint("post_id", "user_id"),
    )
    op.create_index(
        "ix_content_post_audience_post_id", "content_post_audience", ["post_id"]
    )
    op.create_index(
        "ix_content_post_audience_user_id", "content_post_audience", ["user_id"]
    )
    with op.batch_alter_table("user") as batch:
        batch.add_column(
            sa.Column(
                "follows_visibility",
                sa.String(16),
                nullable=False,
                server_default="ALL",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("user") as batch:
        batch.drop_column("follows_visibility")
    op.drop_index(
        "ix_content_post_audience_user_id", table_name="content_post_audience"
    )
    op.drop_index(
        "ix_content_post_audience_post_id", table_name="content_post_audience"
    )
    op.drop_table("content_post_audience")
    op.drop_index("ix_user_follow_follower_created", table_name="user_follow")
    op.drop_index("ix_user_follow_followee_created", table_name="user_follow")
    op.drop_table("user_follow")
