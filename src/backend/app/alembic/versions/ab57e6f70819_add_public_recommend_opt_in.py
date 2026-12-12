"""add independent public recommendation opt-in

Revision ID: ab57e6f70819
Revises: aa46d5e6f708
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "ab57e6f70819"
down_revision = "aa46d5e6f708"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("public_profile", sa.Column("recommend_visible", sa.Boolean(),
                                               nullable=False, server_default=sa.false()))
    op.alter_column("public_profile", "recommend_visible", server_default=None)


def downgrade() -> None:
    op.drop_column("public_profile", "recommend_visible")
