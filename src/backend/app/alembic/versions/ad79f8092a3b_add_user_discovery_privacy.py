"""add user controlled recommendation and invitation privacy

Revision ID: ad79f8092a3b
Revises: ac68f708192a
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "ad79f8092a3b"
down_revision = "ac68f708192a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user", sa.Column("tiros_recommendable", sa.Boolean(), nullable=False,
                                    server_default=sa.true()))
    op.add_column("user", sa.Column("invitation_scope", sa.String(24), nullable=False,
                                    server_default="ANYONE"))
    op.add_column("user", sa.Column("privacy_version", sa.Integer(), nullable=False,
                                    server_default="1"))
    for name in ("tiros_recommendable", "invitation_scope", "privacy_version"):
        op.alter_column("user", name, server_default=None)


def downgrade() -> None:
    op.drop_column("user", "privacy_version")
    op.drop_column("user", "invitation_scope")
    op.drop_column("user", "tiros_recommendable")
