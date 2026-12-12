"""scope agent message idempotency to a session

Revision ID: 8f3c2d1a7b90
Revises: 4313b6cf5bcf
Create Date: 2026-11-22 11:00:00.000000

"""

from alembic import op


# revision identifiers, used by Alembic.
revision = "8f3c2d1a7b90"
down_revision = "4313b6cf5bcf"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_index("ix_agent_message_client_message_id", table_name="agent_message")
    op.create_index(
        op.f("ix_agent_message_client_message_id"),
        "agent_message",
        ["client_message_id"],
        unique=False,
    )
    op.create_unique_constraint(
        "uq_agent_message_session_client_message_id",
        "agent_message",
        ["session_id", "client_message_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_agent_message_session_client_message_id",
        "agent_message",
        type_="unique",
    )
    op.drop_index("ix_agent_message_client_message_id", table_name="agent_message")
    op.create_index(
        op.f("ix_agent_message_client_message_id"),
        "agent_message",
        ["client_message_id"],
        unique=True,
    )
