"""Security hardening before launch: token versions, sign-up consent, access
log, AI-content declaration, deletion timestamps, agent name and look

- user.token_version (revokes older access and reset tokens when bumped)
- user.terms_version / terms_accepted_at / cross_border_consent_at (sign-up
  consent records) and user.deactivated_at (starts the 15-day purge; accounts
  deactivated before this release start it now)
- user_access_log (sign-in log kept for the legal retention period)
- content_post.ai_declared, content_post.deleted_at (backfilled from
  updated_at for posts already deleted), content_comment.deleted_at
- agent_preference.agent_name / agent_look
- index agent_run(started_at) for the daily usage caps
- ai_token_usage (profile-insight tokens, counted in the daily budgets)
- content_post_bookmark.created_at (saved posts sorted by bookmark time;
  existing bookmarks get the migration time)
- contact_relation rows for already-accepted connections (accepting a
  connection now makes both people contacts)
- public_profile.headline (one line on cards)
- content_comment.media_id (one image per comment)
- direct_message.reply_to_id, direct_conversation_setting (pin / mute / hide
  per person), connection_read_cursor (unread counts in matching chats)

Revision ID: n4e5f6a7b8c9
Revises: m2c3d4e5f6a7
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "n4e5f6a7b8c9"
down_revision = "m2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime
    with op.batch_alter_table("user") as batch:
        batch.add_column(
            sa.Column("token_version", sa.Integer(), nullable=False, server_default="0")
        )
        batch.add_column(
            sa.Column(
                "terms_version",
                sqlmodel.sql.sqltypes.AutoString(length=32),
                nullable=True,
            )
        )
        batch.add_column(sa.Column("terms_accepted_at", stamp(), nullable=True))
        batch.add_column(sa.Column("cross_border_consent_at", stamp(), nullable=True))
        batch.add_column(sa.Column("deactivated_at", stamp(), nullable=True))

    user = sa.table(
        "user",
        sa.column("is_active", sa.Boolean()),
        sa.column("deactivated_at", stamp()),
    )
    op.execute(
        user.update()
        .where(user.c.is_active.is_(sa.false()))
        .values(deactivated_at=datetime.now(UTC))
    )

    op.create_table(
        "user_access_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("event", sqlmodel.sql.sqltypes.AutoString(length=24), nullable=False),
        sa.Column("ip", sqlmodel.sql.sqltypes.AutoString(length=45), nullable=True),
        sa.Column(
            "user_agent", sqlmodel.sql.sqltypes.AutoString(length=255), nullable=True
        ),
        sa.Column("created_at", stamp(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_user_access_log_created_at", "user_access_log", ["created_at"])
    op.create_index(
        "ix_user_access_log_user_created", "user_access_log", ["user_id", "created_at"]
    )

    with op.batch_alter_table("content_post") as batch:
        batch.add_column(
            sa.Column(
                "ai_declared", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
        batch.add_column(sa.Column("deleted_at", stamp(), nullable=True))
    post = sa.table(
        "content_post",
        sa.column("status", sa.String()),
        sa.column("updated_at", stamp()),
        sa.column("deleted_at", stamp()),
    )
    op.execute(
        post.update()
        .where(post.c.status == "DELETED")
        .values(deleted_at=post.c.updated_at)
    )
    with op.batch_alter_table("content_comment") as batch:
        batch.add_column(sa.Column("deleted_at", stamp(), nullable=True))

    with op.batch_alter_table("agent_preference") as batch:
        batch.add_column(
            sa.Column(
                "agent_name", sqlmodel.sql.sqltypes.AutoString(length=20), nullable=True
            )
        )
        batch.add_column(sa.Column("agent_look", sa.JSON(), nullable=True))

    op.create_index("ix_agent_run_started_at", "agent_run", ["started_at"])

    op.create_table(
        "ai_token_usage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "source", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False
        ),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("created_at", stamp(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_token_usage_created_at", "ai_token_usage", ["created_at"])
    op.create_index(
        "ix_ai_token_usage_user_created", "ai_token_usage", ["user_id", "created_at"]
    )

    now = datetime.now(UTC)
    with op.batch_alter_table("content_post_bookmark") as batch:
        batch.add_column(sa.Column("created_at", stamp(), nullable=True))
    bookmark = sa.table("content_post_bookmark", sa.column("created_at", stamp()))
    op.execute(bookmark.update().values(created_at=now))
    with op.batch_alter_table("content_post_bookmark") as batch:
        batch.alter_column("created_at", existing_type=stamp(), nullable=False)

    _backfill_contacts(now)

    with op.batch_alter_table("public_profile") as batch:
        batch.add_column(
            sa.Column(
                "headline",
                sqlmodel.sql.sqltypes.AutoString(length=60),
                nullable=False,
                server_default="",
            )
        )
    with op.batch_alter_table("content_comment") as batch:
        batch.add_column(sa.Column("media_id", sa.Uuid(), nullable=True))
        batch.create_unique_constraint("uq_content_comment_media_id", ["media_id"])
        batch.create_foreign_key(
            "fk_content_comment_media_id", "media_object", ["media_id"], ["id"]
        )
    with op.batch_alter_table("direct_message") as batch:
        batch.add_column(sa.Column("reply_to_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_direct_message_reply_to_id", "direct_message", ["reply_to_id"], ["id"]
        )
    op.create_table(
        "direct_conversation_setting",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("pinned", sa.Boolean(), nullable=False),
        sa.Column(
            "mute_mode", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False
        ),
        sa.Column("hidden", sa.Boolean(), nullable=False),
        sa.Column("updated_at", stamp(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["direct_conversation.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", "user_id"),
    )
    op.create_index(
        "ix_direct_conversation_setting_conversation_id",
        "direct_conversation_setting",
        ["conversation_id"],
    )
    op.create_index(
        "ix_direct_conversation_setting_user_id",
        "direct_conversation_setting",
        ["user_id"],
    )
    op.create_table(
        "connection_read_cursor",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("last_read_message_id", sa.Uuid(), nullable=True),
        sa.Column("last_read_at", stamp(), nullable=True),
        sa.Column("updated_at", stamp(), nullable=False),
        sa.ForeignKeyConstraint(["connection_id"], ["connection.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("connection_id", "user_id"),
    )
    op.create_index(
        "ix_connection_read_cursor_connection_id",
        "connection_read_cursor",
        ["connection_id"],
    )
    op.create_index(
        "ix_connection_read_cursor_user_id", "connection_read_cursor", ["user_id"]
    )


def _backfill_contacts(now: datetime) -> None:
    """One ACCEPTED contact_relation per pair with an accepted connection."""
    connection = sa.table(
        "connection",
        sa.column("requester_id", sa.Uuid()),
        sa.column("recipient_id", sa.Uuid()),
        sa.column("status", sa.String()),
        sa.column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime()),
    )
    contact = sa.table(
        "contact_relation",
        sa.column("id", sa.Uuid()),
        sa.column("user_low_id", sa.Uuid()),
        sa.column("user_high_id", sa.Uuid()),
        sa.column("requester_id", sa.Uuid()),
        sa.column("recipient_id", sa.Uuid()),
        sa.column("status", sa.String()),
        sa.column("created_at", sqlmodel.sql.sqltypes.UTCDateTime()),
        sa.column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime()),
        sa.column("version", sa.Integer()),
    )
    bind = op.get_bind()
    existing = {
        (row.user_low_id, row.user_high_id): row
        for row in bind.execute(
            sa.select(
                contact.c.id,
                contact.c.user_low_id,
                contact.c.user_high_id,
                contact.c.status,
                contact.c.version,
            )
        )
    }
    accepted = bind.execute(
        sa.select(connection.c.requester_id, connection.c.recipient_id)
        .where(connection.c.status == "ACCEPTED")
        .order_by(connection.c.updated_at)
    ).all()
    rows = []
    handled: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for requester_id, recipient_id in accepted:
        low, high = sorted((requester_id, recipient_id), key=lambda value: value.int)
        if (low, high) in handled:
            continue
        handled.add((low, high))
        found = existing.get((low, high))
        if found is not None:
            if found.status != "ACCEPTED":
                bind.execute(
                    contact.update()
                    .where(contact.c.id == found.id)
                    .values(
                        status="ACCEPTED", version=found.version + 1, updated_at=now
                    )
                )
            continue
        rows.append(
            {
                "id": uuid.uuid4(),
                "user_low_id": low,
                "user_high_id": high,
                "requester_id": requester_id,
                "recipient_id": recipient_id,
                "status": "ACCEPTED",
                "created_at": now,
                "updated_at": now,
                "version": 1,
            }
        )
    if rows:
        op.bulk_insert(contact, rows)


def downgrade() -> None:
    op.drop_index(
        "ix_connection_read_cursor_user_id", table_name="connection_read_cursor"
    )
    op.drop_index(
        "ix_connection_read_cursor_connection_id", table_name="connection_read_cursor"
    )
    op.drop_table("connection_read_cursor")
    op.drop_index(
        "ix_direct_conversation_setting_user_id",
        table_name="direct_conversation_setting",
    )
    op.drop_index(
        "ix_direct_conversation_setting_conversation_id",
        table_name="direct_conversation_setting",
    )
    op.drop_table("direct_conversation_setting")
    with op.batch_alter_table("direct_message") as batch:
        batch.drop_constraint("fk_direct_message_reply_to_id", type_="foreignkey")
        batch.drop_column("reply_to_id")
    with op.batch_alter_table("content_comment") as batch:
        batch.drop_constraint("fk_content_comment_media_id", type_="foreignkey")
        batch.drop_constraint("uq_content_comment_media_id", type_="unique")
        batch.drop_column("media_id")
    with op.batch_alter_table("public_profile") as batch:
        batch.drop_column("headline")
    # Contact rows made for accepted connections stay (they are valid data).
    with op.batch_alter_table("content_post_bookmark") as batch:
        batch.drop_column("created_at")
    op.drop_index("ix_ai_token_usage_user_created", table_name="ai_token_usage")
    op.drop_index("ix_ai_token_usage_created_at", table_name="ai_token_usage")
    op.drop_table("ai_token_usage")
    op.drop_index("ix_agent_run_started_at", table_name="agent_run")
    with op.batch_alter_table("agent_preference") as batch:
        batch.drop_column("agent_look")
        batch.drop_column("agent_name")
    with op.batch_alter_table("content_comment") as batch:
        batch.drop_column("deleted_at")
    with op.batch_alter_table("content_post") as batch:
        batch.drop_column("deleted_at")
        batch.drop_column("ai_declared")
    op.drop_index("ix_user_access_log_user_created", table_name="user_access_log")
    op.drop_index("ix_user_access_log_created_at", table_name="user_access_log")
    op.drop_table("user_access_log")
    with op.batch_alter_table("user") as batch:
        batch.drop_column("deactivated_at")
        batch.drop_column("cross_border_consent_at")
        batch.drop_column("terms_accepted_at")
        batch.drop_column("terms_version")
        batch.drop_column("token_version")
