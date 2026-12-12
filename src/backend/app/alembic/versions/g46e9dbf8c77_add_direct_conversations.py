"""add direct conversations

Revision ID: g46e9dbf8c77
Revises: f35d8cae7b66
"""

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "g46e9dbf8c77"
down_revision = "f35d8cae7b66"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "direct_conversation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("connection_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("next_message_seq", sa.Integer(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["connection_id"], ["connection.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_direct_conversation_connection_id"),
        "direct_conversation",
        ["connection_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_direct_conversation_status"),
        "direct_conversation",
        ["status"],
    )

    op.create_table(
        "direct_message",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("sender_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("client_message_id", sa.Uuid(), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("edited_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("deleted_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["direct_conversation.id"]),
        sa.ForeignKeyConstraint(["sender_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", "sender_id", "client_message_id"),
        sa.UniqueConstraint("conversation_id", "seq"),
    )
    for column in ("client_message_id", "conversation_id", "sender_id"):
        op.create_index(op.f(f"ix_direct_message_{column}"), "direct_message", [column])


def downgrade() -> None:
    op.drop_table("direct_message")
    op.drop_table("direct_conversation")
