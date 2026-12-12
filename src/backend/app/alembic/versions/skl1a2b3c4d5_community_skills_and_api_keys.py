"""群聊机器人自定义技能与开放 API 密钥（飞书 / 外部接口联动）

Revision ID: skl1a2b3c4d5
Revises: gde1a2b3c4d5
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "skl1a2b3c4d5"
down_revision = "gde1a2b3c4d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "community_bot_skill",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=40), nullable=False),
        sa.Column("trigger", sa.String(length=32), nullable=False),
        sa.Column("description", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("skill_type", sa.String(length=24), nullable=False, server_default="PROMPT"),
        sa.Column("config_json", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("community_id", "trigger", name="ux_community_bot_skill_trigger"),
    )
    op.create_index(
        "ix_community_bot_skill_community_id",
        "community_bot_skill",
        ["community_id"],
        unique=False,
    )
    op.create_index(
        "ix_community_bot_skill_cid_enabled",
        "community_bot_skill",
        ["community_id", "enabled"],
        unique=False,
    )

    op.create_table(
        "user_api_key",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("key_prefix", sa.String(length=24), nullable=False),
        sa.Column("key_hash", sa.String(length=64), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("key_hash"),
    )
    op.create_index("ix_user_api_key_key_hash", "user_api_key", ["key_hash"], unique=True)
    op.create_index("ix_user_api_key_user_id", "user_api_key", ["user_id"], unique=False)
    op.create_index(
        "ix_user_api_key_user_created",
        "user_api_key",
        ["user_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_user_api_key_user_created", table_name="user_api_key")
    op.drop_index("ix_user_api_key_user_id", table_name="user_api_key")
    op.drop_index("ix_user_api_key_key_hash", table_name="user_api_key")
    op.drop_table("user_api_key")
    op.drop_index("ix_community_bot_skill_cid_enabled", table_name="community_bot_skill")
    op.drop_index("ix_community_bot_skill_community_id", table_name="community_bot_skill")
    op.drop_table("community_bot_skill")
