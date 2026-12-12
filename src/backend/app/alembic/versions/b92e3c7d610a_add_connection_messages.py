"""Persist messages between matched accounts."""

import sqlalchemy as sa
from alembic import op

revision = "b92e3c7d610a"
down_revision = "a8d2f4c61b73"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "connection_message",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("connection_id", sa.Uuid(), sa.ForeignKey("connection.id"), nullable=False),
        sa.Column("sender_id", sa.Uuid(), sa.ForeignKey("user.id"), nullable=False),
        sa.Column("client_message_id", sa.Uuid(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("connection_id", "sender_id", "client_message_id"),
    )
    op.create_index("ix_connection_message_history", "connection_message", ["connection_id", "created_at", "id"])


def downgrade() -> None:
    op.drop_table("connection_message")