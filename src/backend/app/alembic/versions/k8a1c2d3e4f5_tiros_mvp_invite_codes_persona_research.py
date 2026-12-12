"""Tiros MVP: invite codes, personal page, profile insights, web research

Revision ID: k8a1c2d3e4f5
Revises: af91a02b3c4d
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "k8a1c2d3e4f5"
down_revision = "af91a02b3c4d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("community") as batch:
        batch.add_column(
            sa.Column(
                "max_members", sa.Integer(), nullable=False, server_default="500"
            )
        )

    with op.batch_alter_table("community_invite") as batch:
        batch.add_column(
            sa.Column("code", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=True)
        )
        batch.add_column(sa.Column("retired_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True))
        batch.create_index("ix_community_invite_code", ["code"], unique=True)

    op.create_table(
        "invite_code_attempt",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scope_key", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.Column("succeeded", sa.Boolean(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_invite_code_attempt_scope_time",
        "invite_code_attempt",
        ["scope_key", "created_at"],
    )

    with op.batch_alter_table("profile") as batch:
        batch.add_column(
            sa.Column("cards", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
        )
        batch.add_column(
            sa.Column(
                "cards_visibility",
                sqlmodel.sql.sqltypes.AutoString(length=16),
                nullable=False,
                server_default="PUBLIC",
            )
        )
        batch.add_column(
            sa.Column("tags", sa.JSON(), nullable=False, server_default=sa.text("'[]'"))
        )
        batch.add_column(
            sa.Column(
                "featured_tags", sa.JSON(), nullable=False, server_default=sa.text("'[]'")
            )
        )

    op.create_table(
        "profile_insight",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("category", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("text", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("visibility", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("generation_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("confirmed_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_profile_insight_owner_id", "profile_insight", ["owner_id"])
    op.create_index(
        "ix_profile_insight_owner_status", "profile_insight", ["owner_id", "status"]
    )

    op.create_table(
        "profile_insight_exclusion",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("category", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("text", sqlmodel.sql.sqltypes.AutoString(length=64), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_profile_insight_exclusion_owner_id",
        "profile_insight_exclusion",
        ["owner_id"],
    )

    op.create_table(
        "profile_insight_state",
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("last_generated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("messages_at_last_generation", sa.Integer(), nullable=False),
        sa.Column("generation_count", sa.Integer(), nullable=False),
        sa.Column("reminder_generation_id", sa.Uuid(), nullable=True),
        sa.Column("reminder_mentioned_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("last_error", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("owner_id"),
    )

    op.create_table(
        "web_search_usage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("usage_day", sqlmodel.sql.sqltypes.AutoString(length=10), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("status", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column("query_count", sa.Integer(), nullable=False),
        sa.Column("source_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_web_search_usage_user_day", "web_search_usage", ["user_id", "usage_day"]
    )


def downgrade() -> None:
    op.drop_index("ix_web_search_usage_user_day", table_name="web_search_usage")
    op.drop_table("web_search_usage")
    op.drop_table("profile_insight_state")
    op.drop_index(
        "ix_profile_insight_exclusion_owner_id", table_name="profile_insight_exclusion"
    )
    op.drop_table("profile_insight_exclusion")
    op.drop_index("ix_profile_insight_owner_status", table_name="profile_insight")
    op.drop_index("ix_profile_insight_owner_id", table_name="profile_insight")
    op.drop_table("profile_insight")
    with op.batch_alter_table("profile") as batch:
        batch.drop_column("featured_tags")
        batch.drop_column("tags")
        batch.drop_column("cards_visibility")
        batch.drop_column("cards")
    op.drop_index("ix_invite_code_attempt_scope_time", table_name="invite_code_attempt")
    op.drop_table("invite_code_attempt")
    with op.batch_alter_table("community_invite") as batch:
        batch.drop_index("ix_community_invite_code")
        batch.drop_column("retired_at")
        batch.drop_column("code")
    with op.batch_alter_table("community") as batch:
        batch.drop_column("max_members")
