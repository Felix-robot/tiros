"""align judgment set unique index

Revision ID: e6b4a8d73c21
Revises: d5e7b2c41f90
"""

from alembic import op

revision = "e6b4a8d73c21"
down_revision = "d5e7b2c41f90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("judgment_set_version_key", "judgment_set", type_="unique")
    op.drop_index("ix_judgment_set_version", table_name="judgment_set")
    op.create_index(
        "ix_judgment_set_version", "judgment_set", ["version"], unique=True
    )


def downgrade() -> None:
    op.drop_index("ix_judgment_set_version", table_name="judgment_set")
    op.create_index(
        "ix_judgment_set_version", "judgment_set", ["version"], unique=False
    )
    op.create_unique_constraint(
        "judgment_set_version_key", "judgment_set", ["version"]
    )
