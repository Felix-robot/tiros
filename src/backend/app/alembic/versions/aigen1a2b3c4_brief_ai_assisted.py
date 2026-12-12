"""AI 生成内容标识: community_brief.ai_assisted (brief saved from a Tiro draft)

Revision ID: aigen1a2b3c4
Revises: pstk1a2b3c4d
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "aigen1a2b3c4"
down_revision = "pstk1a2b3c4d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "community_brief",
        sa.Column(
            "ai_assisted", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    with op.batch_alter_table("community_brief") as batch:
        batch.drop_column("ai_assisted")
