"""add community messaging and moderation

Revision ID: e24c7b9d6a55
Revises: d13b6a8c5f44
"""

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "e24c7b9d6a55"
down_revision = "d13b6a8c5f44"
branch_labels = None
depends_on = None

UTC = sqlmodel.sql.sqltypes.UTCDateTime


def upgrade() -> None:
    op.create_table(
        "community_room",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("room_type", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("next_message_seq", sa.Integer(), nullable=False),
        sa.Column("next_event_seq", sa.Integer(), nullable=False),
        sa.Column("created_at", UTC(), nullable=False),
        sa.Column("updated_at", UTC(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("community_id", "name"),
    )
    for column in ("community_id", "created_by", "room_type", "status"):
        op.create_index(op.f(f"ix_community_room_{column}"), "community_room", [column])

    op.create_table(
        "community_message",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("sender_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("client_message_id", sa.Uuid(), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_json", sa.JSON(), nullable=False),
        sa.Column("reply_to_id", sa.Uuid(), nullable=True),
        sa.Column("edited_at", UTC(), nullable=True),
        sa.Column("deleted_at", UTC(), nullable=True),
        sa.Column("moderation_status", sa.String(length=32), nullable=False),
        sa.Column("created_at", UTC(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["reply_to_id"], ["community_message.id"]),
        sa.ForeignKeyConstraint(["room_id"], ["community_room.id"]),
        sa.ForeignKeyConstraint(["sender_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("room_id", "seq"),
        sa.UniqueConstraint("room_id", "sender_id", "client_message_id"),
    )
    for column in (
        "client_message_id",
        "community_id",
        "moderation_status",
        "reply_to_id",
        "room_id",
        "sender_id",
    ):
        op.create_index(
            op.f(f"ix_community_message_{column}"), "community_message", [column]
        )

    op.create_table(
        "community_room_event",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", UTC(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["message_id"], ["community_message.id"]),
        sa.ForeignKeyConstraint(["room_id"], ["community_room.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("room_id", "seq"),
    )
    for column in ("community_id", "event_type", "message_id", "room_id"):
        op.create_index(
            op.f(f"ix_community_room_event_{column}"),
            "community_room_event",
            [column],
        )

    op.create_table(
        "message_read_cursor",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("last_read_seq", sa.Integer(), nullable=False),
        sa.Column("updated_at", UTC(), nullable=False),
        sa.ForeignKeyConstraint(["room_id"], ["community_room.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("room_id", "user_id"),
    )
    op.create_index(
        op.f("ix_message_read_cursor_room_id"), "message_read_cursor", ["room_id"]
    )
    op.create_index(
        op.f("ix_message_read_cursor_user_id"), "message_read_cursor", ["user_id"]
    )

    op.create_table(
        "content_report",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("room_id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.Uuid(), nullable=False),
        sa.Column("reporter_id", sa.Uuid(), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("details", sa.String(length=2000), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("created_at", UTC(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["message_id"], ["community_message.id"]),
        sa.ForeignKeyConstraint(["reporter_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["room_id"], ["community_room.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("reporter_id", "message_id", "reason_code"),
    )
    for column in (
        "community_id",
        "message_id",
        "reason_code",
        "reporter_id",
        "room_id",
        "status",
    ):
        op.create_index(op.f(f"ix_content_report_{column}"), "content_report", [column])

    op.create_table(
        "moderation_action",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("target_user_id", sa.Uuid(), nullable=True),
        sa.Column("message_id", sa.Uuid(), nullable=True),
        sa.Column("action_type", sa.String(length=32), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("details", sa.String(length=2000), nullable=True),
        sa.Column("created_at", UTC(), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["message_id"], ["community_message.id"]),
        sa.ForeignKeyConstraint(["target_user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    for column in (
        "action_type",
        "actor_id",
        "community_id",
        "message_id",
        "target_user_id",
    ):
        op.create_index(
            op.f(f"ix_moderation_action_{column}"), "moderation_action", [column]
        )

    op.create_table(
        "community_member_mute",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("muted_by", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("details", sa.String(length=2000), nullable=True),
        sa.Column("expires_at", UTC(), nullable=True),
        sa.Column("created_at", UTC(), nullable=False),
        sa.Column("updated_at", UTC(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["muted_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("community_id", "user_id"),
    )
    for column in ("community_id", "muted_by", "status", "user_id"):
        op.create_index(
            op.f(f"ix_community_member_mute_{column}"),
            "community_member_mute",
            [column],
        )


def downgrade() -> None:
    op.drop_table("community_member_mute")
    op.drop_table("moderation_action")
    op.drop_table("content_report")
    op.drop_table("message_read_cursor")
    op.drop_table("community_room_event")
    op.drop_table("community_message")
    op.drop_table("community_room")
