"""allow group owners to control Tiros lookup

Revision ID: z35f3c4d5e66
Revises: y24e2b3c4d55
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "z35f3c4d5e66"
down_revision = "y24e2b3c4d55"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("community", sa.Column("allow_tiros", sa.Boolean(), nullable=False,
                                         server_default=sa.true()))
    op.alter_column("community", "allow_tiros", server_default=None)


def downgrade() -> None:
    op.drop_column("community", "allow_tiros")
