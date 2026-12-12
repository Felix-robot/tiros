"""add user controlled agent memory and public tag access

Revision ID: ae80f91a2b3c
Revises: ad79f8092a3b
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "ae80f91a2b3c"
down_revision = "ad79f8092a3b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("agent_preference", sa.Column("use_memory", sa.Boolean(), nullable=False,
                                                  server_default=sa.true()))
    op.add_column("agent_preference", sa.Column("use_public_tags", sa.Boolean(), nullable=False,
                                                  server_default=sa.true()))
    op.alter_column("agent_preference", "use_memory", server_default=None)
    op.alter_column("agent_preference", "use_public_tags", server_default=None)


def downgrade() -> None:
    op.drop_column("agent_preference", "use_public_tags")
    op.drop_column("agent_preference", "use_memory")
