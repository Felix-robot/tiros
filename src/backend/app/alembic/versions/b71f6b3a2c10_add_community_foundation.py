"""add community foundation

Revision ID: b71f6b3a2c10
Revises: a8d2f4c61b73
"""

import sqlalchemy as sa
from alembic import op

revision = "b71f6b3a2c10"
down_revision = "a8d2f4c61b73"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "community",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.String(length=5000), nullable=True),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("join_policy", sa.String(length=32), nullable=False),
        sa.Column("profile_policy", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["owner_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug"),
    )
    op.create_index(op.f("ix_community_name"), "community", ["name"])
    op.create_index(op.f("ix_community_owner_id"), "community", ["owner_id"])
    op.create_index(op.f("ix_community_slug"), "community", ["slug"], unique=True)
    op.create_index(op.f("ix_community_status"), "community", ["status"])

    op.create_table(
        "community_membership",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("joined_via_invite_id", sa.Uuid(), nullable=True),
        sa.Column("joined_at", sa.DateTime(), nullable=True),
        sa.Column("left_at", sa.DateTime(), nullable=True),
        sa.Column("banned_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("community_id", "user_id"),
    )
    op.create_index(
        op.f("ix_community_membership_community_id"),
        "community_membership",
        ["community_id"],
    )
    op.create_index(
        op.f("ix_community_membership_joined_via_invite_id"),
        "community_membership",
        ["joined_via_invite_id"],
    )
    op.create_index(
        op.f("ix_community_membership_role"), "community_membership", ["role"]
    )
    op.create_index(
        op.f("ix_community_membership_status"), "community_membership", ["status"]
    )
    op.create_index(
        op.f("ix_community_membership_user_id"),
        "community_membership",
        ["user_id"],
    )

    op.create_table(
        "community_invite",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("default_role", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=False),
        sa.Column("used_count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("allowed_email_domains", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_index(
        op.f("ix_community_invite_community_id"),
        "community_invite",
        ["community_id"],
    )
    op.create_index(
        op.f("ix_community_invite_created_by"),
        "community_invite",
        ["created_by"],
    )
    op.create_index(
        op.f("ix_community_invite_status"), "community_invite", ["status"]
    )
    op.create_index(
        op.f("ix_community_invite_token_hash"),
        "community_invite",
        ["token_hash"],
        unique=True,
    )
    op.create_foreign_key(
        "fk_community_membership_joined_via_invite_id_community_invite",
        "community_membership",
        "community_invite",
        ["joined_via_invite_id"],
        ["id"],
    )

    op.create_table(
        "community_invite_redemption",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("invite_id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("redeemed_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["invite_id"], ["community_invite.id"]),
        sa.ForeignKeyConstraint(["membership_id"], ["community_membership.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("invite_id", "user_id"),
        sa.UniqueConstraint("user_id", "idempotency_key"),
    )
    op.create_index(
        op.f("ix_community_invite_redemption_community_id"),
        "community_invite_redemption",
        ["community_id"],
    )
    op.create_index(
        op.f("ix_community_invite_redemption_invite_id"),
        "community_invite_redemption",
        ["invite_id"],
    )
    op.create_index(
        op.f("ix_community_invite_redemption_user_id"),
        "community_invite_redemption",
        ["user_id"],
    )


def downgrade() -> None:
    op.drop_table("community_invite_redemption")
    op.drop_table("community_membership")
    op.drop_table("community_invite")
    op.drop_table("community")
