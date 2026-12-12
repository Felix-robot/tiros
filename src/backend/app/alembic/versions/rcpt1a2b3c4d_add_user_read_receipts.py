"""user.read_receipts (发送已读回执)

Revision ID: rcpt1a2b3c4d
Revises: cmpl1a2b3c4d
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "rcpt1a2b3c4d"
down_revision = "cmpl1a2b3c4d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user",
        sa.Column(
            "read_receipts", sa.Boolean(), nullable=False, server_default=sa.true()
        ),
    )


def downgrade() -> None:
    op.drop_column("user", "read_receipts")
