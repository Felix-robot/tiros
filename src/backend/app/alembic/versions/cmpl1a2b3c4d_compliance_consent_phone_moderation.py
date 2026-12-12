"""compliance: consent_record, user_phone, phone_code, moderation_flag

Revision ID: cmpl1a2b3c4d
Revises: aigen1a2b3c4
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "cmpl1a2b3c4d"
down_revision = "aigen1a2b3c4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "consent_record",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=True),
        sa.Column("device_id", sa.String(64), nullable=True),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("cross_border", sa.Boolean(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    )
    op.create_index("ix_consent_record_user_id", "consent_record", ["user_id"])
    op.create_index("ix_consent_record_device_id", "consent_record", ["device_id"])
    op.create_table(
        "user_phone",
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("phone_e164", sa.String(20), nullable=False),
        sa.Column("verified_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    )
    op.create_index("ix_user_phone_phone_e164", "user_phone", ["phone_e164"], unique=True)
    op.create_table(
        "phone_code",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("phone_e164", sa.String(20), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("expires_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("used_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
    )
    op.create_index("ix_phone_code_user_id", "phone_code", ["user_id"])
    op.create_index("ix_phone_code_phone_e164", "phone_code", ["phone_e164"])
    op.create_table(
        "moderation_flag",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
        sa.Column("ref_id", sa.String(64), nullable=True),
        sa.Column("excerpt", sa.String(500), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=True),
        sa.Column("label", sa.String(64), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("resolved_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("resolved_by", sa.Uuid(), nullable=True),
    )
    op.create_index("ix_moderation_flag_kind", "moderation_flag", ["kind"])
    op.create_index("ix_moderation_flag_user_id", "moderation_flag", ["user_id"])
    op.create_index("ix_moderation_flag_status", "moderation_flag", ["status"])


def downgrade() -> None:
    op.drop_table("moderation_flag")
    op.drop_table("phone_code")
    op.drop_table("user_phone")
    op.drop_table("consent_record")
