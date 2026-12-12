"""restrict message history to membership start when configured

Revision ID: w02c091a2b33
Revises: v91bf8091a22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "w02c091a2b33"
down_revision = "v91bf8091a22"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("community", sa.Column("history_visible_to_new_members", sa.Boolean(),
                                         nullable=False, server_default=sa.true()))
    op.alter_column("community", "history_visible_to_new_members", server_default=None)


def downgrade() -> None:
    op.drop_column("community", "history_visible_to_new_members")
