"""let group owners choose who can create invitations

Revision ID: y24e2b3c4d55
Revises: x13d1a2b3c44
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "y24e2b3c4d55"
down_revision = "x13d1a2b3c44"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("community", sa.Column("invite_policy", sqlmodel.sql.sqltypes.AutoString(length=16),
                                         nullable=False, server_default="ADMINS"))
    op.alter_column("community", "invite_policy", server_default=None)


def downgrade() -> None:
    op.drop_column("community", "invite_policy")
