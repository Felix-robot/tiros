"""add idempotent reactions for V6 comments

Revision ID: af91a02b3c4d
Revises: ae80f91a2b3c
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "af91a02b3c4d"
down_revision = "ae80f91a2b3c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "content_comment_reaction",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("comment_id", sa.Uuid(), sa.ForeignKey("content_comment.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.UniqueConstraint("comment_id", "user_id"),
    )
    op.create_index("ix_content_comment_reaction_comment_id", "content_comment_reaction", ["comment_id"])
    op.create_index("ix_content_comment_reaction_user_id", "content_comment_reaction", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_content_comment_reaction_user_id", table_name="content_comment_reaction")
    op.drop_index("ix_content_comment_reaction_comment_id", table_name="content_comment_reaction")
    op.drop_table("content_comment_reaction")
