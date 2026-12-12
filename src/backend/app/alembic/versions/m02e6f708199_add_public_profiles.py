"""add opt-in public profiles and confirmed public tags

Revision ID: m02e6f708199
Revises: l91d5e6f7088
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "m02e6f708199"
down_revision = "l91d5e6f7088"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "public_profile",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("handle", sa.String(32), nullable=False),
        sa.Column("display_name", sa.String(80), nullable=False),
        sa.Column("bio", sa.String(1000), nullable=False),
        sa.Column("visibility", sa.String(20), nullable=False),
        sa.Column("search_visible", sa.Boolean(), nullable=False),
        sa.Column("reply_history_visible", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("updated_at", stamp, nullable=False),
    )
    op.create_index("ix_public_profile_user_id", "public_profile", ["user_id"], unique=True)
    op.create_index("ix_public_profile_handle", "public_profile", ["handle"], unique=True)
    op.create_table(
        "public_profile_tag",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("text", sa.String(40), nullable=False),
        sa.Column("normalized_tag", sa.String(40), nullable=False),
        sa.Column("confirmed_at", stamp, nullable=False),
        sa.UniqueConstraint("user_id", "normalized_tag"),
    )
    op.create_index("ix_public_profile_tag_user_id", "public_profile_tag", ["user_id"])


def downgrade() -> None:
    op.drop_table("public_profile_tag")
    op.drop_table("public_profile")
