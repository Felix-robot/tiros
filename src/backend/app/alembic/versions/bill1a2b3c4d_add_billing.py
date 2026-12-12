"""billing: entitlements, orders, redeem codes

Revision ID: bill1a2b3c4d
Revises: stk7a1b2c3d4
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "bill1a2b3c4d"
down_revision = "stk7a1b2c3d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = sqlmodel.sql.sqltypes.AutoString
T = sqlmodel.sql.sqltypes.UTCDateTime


def upgrade() -> None:
    op.create_table(
        "billing_order",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=True),
        sa.Column("sku", S(length=32), nullable=False),
        sa.Column("plan", S(length=16), nullable=False),
        sa.Column("amount_fen", sa.Integer(), nullable=False),
        sa.Column("currency", S(length=8), nullable=False),
        sa.Column("provider", S(length=16), nullable=False),
        sa.Column("provider_ref", S(length=128), nullable=True),
        sa.Column("status", S(length=16), nullable=False),
        sa.Column("contact", S(length=100), nullable=False),
        sa.Column("confirmed_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", T(), nullable=False),
        sa.Column("paid_at", T(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["confirmed_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_billing_order_user_id", "billing_order", ["user_id"])
    op.create_index("ix_billing_order_status", "billing_order", ["status"])
    op.create_table(
        "billing_redeem_code",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code_hash", S(length=64), nullable=False),
        sa.Column("hint", S(length=8), nullable=False),
        sa.Column("plan", S(length=16), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("batch", S(length=64), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", T(), nullable=False),
        sa.Column("expires_at", T(), nullable=True),
        sa.Column("redeemed_by", sa.Uuid(), nullable=True),
        sa.Column("redeemed_at", T(), nullable=True),
        sa.Column("redeemed_community_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["redeemed_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["redeemed_community_id"], ["community.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code_hash"),
    )
    op.create_table(
        "billing_entitlement",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("scope", S(length=16), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("community_id", sa.Uuid(), nullable=True),
        sa.Column("plan", S(length=16), nullable=False),
        sa.Column("starts_at", T(), nullable=False),
        sa.Column("ends_at", T(), nullable=False),
        sa.Column("source", S(length=16), nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=True),
        sa.Column("redeem_code_id", sa.Uuid(), nullable=True),
        sa.Column("granted_by", sa.Uuid(), nullable=True),
        sa.Column("note", S(length=200), nullable=False),
        sa.Column("revoked_at", T(), nullable=True),
        sa.Column("created_at", T(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["order_id"], ["billing_order.id"]),
        sa.ForeignKeyConstraint(["redeem_code_id"], ["billing_redeem_code.id"]),
        sa.ForeignKeyConstraint(["granted_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_billing_ent_user_active", "billing_entitlement", ["user_id", "ends_at"]
    )
    op.create_index(
        "ix_billing_ent_comm_active", "billing_entitlement", ["community_id", "ends_at"]
    )


def downgrade() -> None:
    op.drop_table("billing_entitlement")
    op.drop_table("billing_redeem_code")
    op.drop_table("billing_order")
