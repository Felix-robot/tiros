"""add V6 community presentation kind

Revision ID: p35b92a3b4cc
Revises: o24a8192a3bb
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "p35b92a3b4cc"
down_revision = "o24a8192a3bb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "community", sa.Column("kind", sa.String(32), nullable=False,
                               server_default="GROUP")
    )
    op.create_index("ix_community_kind", "community", ["kind"])


def downgrade() -> None:
    op.drop_index("ix_community_kind", table_name="community")
    op.drop_column("community", "kind")
