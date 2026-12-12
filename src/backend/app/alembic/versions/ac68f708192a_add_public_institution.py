"""add self-declared institution to public profile

Revision ID: ac68f708192a
Revises: ab57e6f70819
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "ac68f708192a"
down_revision = "ab57e6f70819"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("public_profile", sa.Column("institution", sa.String(120), nullable=False,
                                               server_default=""))
    op.alter_column("public_profile", "institution", server_default=None)
    op.create_index("ix_public_profile_institution_trgm", "public_profile", ["institution"],
                    postgresql_using="gin", postgresql_ops={"institution": "gin_trgm_ops"})


def downgrade() -> None:
    op.drop_index("ix_public_profile_institution_trgm", table_name="public_profile")
    op.drop_column("public_profile", "institution")
