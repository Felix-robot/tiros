"""Add opt-in PA cards and anonymous chat limits."""

import sqlalchemy as sa
from alembic import op

revision = "c83a5f9d102b"
down_revision = "b92e3c7d610a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pa_share",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("display_name", sa.String(60), nullable=False),
        sa.Column("tone", sa.Integer(), nullable=False),
        sa.Column("window_started_at", sa.DateTime(), nullable=False),
        sa.Column("window_count", sa.Integer(), nullable=False),
    )
    op.create_index("ix_pa_share_owner_id", "pa_share", ["owner_id"], unique=True)


def downgrade() -> None:
    op.drop_table("pa_share")