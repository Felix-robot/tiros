"""社团版 / 赛事版群工具：群公告、组队卡片

Revision ID: org1a2b3c4d5
Revises: bill1a2b3c4d
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "org1a2b3c4d5"
down_revision = "bill1a2b3c4d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = sqlmodel.sql.sqltypes.AutoString
T = sqlmodel.sql.sqltypes.UTCDateTime


def upgrade() -> None:
    op.create_table(
        "community_announcement",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", T(), nullable=False),
        sa.Column("updated_at", T(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["updated_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_community_announcement_community_id",
        "community_announcement",
        ["community_id"],
        unique=True,
    )
    op.create_table(
        "team_card",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("skills", S(length=120), nullable=False),
        sa.Column("looking_for", S(length=120), nullable=False),
        sa.Column("roles", sa.JSON(), nullable=False),
        sa.Column("team_size", sa.Integer(), nullable=False),
        sa.Column("have_count", sa.Integer(), nullable=False),
        sa.Column("note", S(length=300), nullable=False),
        sa.Column("status", S(length=16), nullable=False),
        sa.Column("applicants", sa.JSON(), nullable=False),
        sa.Column("created_at", T(), nullable=False),
        sa.Column("updated_at", T(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("community_id", "user_id"),
    )
    op.create_index("ix_team_card_community_id", "team_card", ["community_id"])
    op.create_index("ix_team_card_user_id", "team_card", ["user_id"])
    op.create_index("ix_team_card_status", "team_card", ["status"])


def downgrade() -> None:
    op.drop_table("team_card")
    op.drop_table("community_announcement")
