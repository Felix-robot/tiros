"""persist private per-member community display and notification settings

Revision ID: v91bf8091a22
Revises: u80ae7f80911
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "v91bf8091a22"
down_revision = "u80ae7f80911"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "community_member_setting",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("community_id", sa.Uuid(), sa.ForeignKey("community.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("alias", sqlmodel.sql.sqltypes.AutoString(length=30), nullable=False),
        sa.Column("nickname", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=False),
        sa.Column("pinned", sa.Boolean(), nullable=False),
        sa.Column("mute_mode", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("hidden", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("community_id", "user_id"),
    )
    op.create_index("ix_community_member_setting_community_id", "community_member_setting", ["community_id"])
    op.create_index("ix_community_member_setting_user_id", "community_member_setting", ["user_id"])


def downgrade() -> None:
    op.drop_table("community_member_setting")
