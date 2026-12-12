"""Google 登录：外部登录身份表 user_identity

Revision ID: gid1a2b3c4d5
Revises: org1a2b3c4d5
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "gid1a2b3c4d5"
down_revision = "org1a2b3c4d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = sqlmodel.sql.sqltypes.AutoString
T = sqlmodel.sql.sqltypes.UTCDateTime


def upgrade() -> None:
    op.create_table(
        "user_identity",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("provider", S(length=16), nullable=False),
        sa.Column("subject", S(length=255), nullable=False),
        sa.Column("email", S(length=255), nullable=True),
        sa.Column("created_at", T(), nullable=False),
        sa.Column("last_login_at", T(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_identity_user_id", "user_identity", ["user_id"])
    op.create_index(
        "ux_user_identity_provider_subject",
        "user_identity",
        ["provider", "subject"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ux_user_identity_provider_subject", table_name="user_identity")
    op.drop_index("ix_user_identity_user_id", table_name="user_identity")
    op.drop_table("user_identity")
