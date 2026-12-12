"""add content reports and resolution audit

Revision ID: n13f708192aa
Revises: m02e6f708199
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "n13f708192aa"
down_revision = "m02e6f708199"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "content_post_report",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("reporter_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("post_id", sa.Uuid(), sa.ForeignKey("content_post.id")),
        sa.Column("comment_id", sa.Uuid(), sa.ForeignKey("content_comment.id")),
        sa.Column("reason_code", sa.String(40), nullable=False),
        sa.Column("details", sa.String(2000), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("resolution", sa.String(20)),
        sa.Column("resolved_by", sa.Uuid(), sa.ForeignKey("user.id")),
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("resolved_at", stamp),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("reporter_id", "post_id", "reason_code"),
        sa.UniqueConstraint("reporter_id", "comment_id", "reason_code"),
        sa.CheckConstraint("(post_id IS NULL) <> (comment_id IS NULL)", name="ck_content_report_one_target"),
    )
    for column in ("reporter_id", "post_id", "comment_id", "reason_code", "status"):
        op.create_index(f"ix_content_post_report_{column}", "content_post_report", [column])


def downgrade() -> None:
    op.drop_table("content_post_report")
