"""structured content (share cards) on direct messages

Revision ID: dmshare0c1a2
Revises: p6b7c8d9e0f1
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "dmshare0c1a2"
down_revision = "p6b7c8d9e0f1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("direct_message", sa.Column("content_json", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("direct_message", "content_json")
