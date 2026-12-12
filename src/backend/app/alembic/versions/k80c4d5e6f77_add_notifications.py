"""add minimal in-app notifications

Revision ID: k80c4d5e6f77
Revises: j79b3c4d5e66
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "k80c4d5e6f77"
down_revision = "j79b3c4d5e66"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("community_invite", sa.Column("source", sa.String(64), nullable=False, server_default="DIRECT"))
    op.create_index("ix_community_invite_source", "community_invite", ["source"])
    op.create_table(
        "user_notification",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("event_id", sa.Uuid(), sa.ForeignKey("outbox_event.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("resource_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("read_at", sqlmodel.sql.sqltypes.UTCDateTime()),
        sa.UniqueConstraint("event_id", "user_id"),
    )
    op.create_index("ix_user_notification_event_id", "user_notification", ["event_id"])
    op.create_index("ix_user_notification_user_id", "user_notification", ["user_id"])
    op.create_index("ix_user_notification_resource_id", "user_notification", ["resource_id"])
    op.create_table(
        "notification_preference",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.UniqueConstraint("user_id", "event_type"),
    )
    op.create_index("ix_notification_preference_user_id", "notification_preference", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_community_invite_source", table_name="community_invite")
    op.drop_column("community_invite", "source")
    op.drop_table("notification_preference")
    op.drop_table("user_notification")
