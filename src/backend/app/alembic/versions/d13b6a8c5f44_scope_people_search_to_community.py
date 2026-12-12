"""scope people search to community

Revision ID: d13b6a8c5f44
Revises: c10d7e4f8a22
"""

import sqlalchemy as sa
from alembic import op

revision = "d13b6a8c5f44"
down_revision = "c10d7e4f8a22"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "demand_request", sa.Column("community_id", sa.Uuid(), nullable=True)
    )
    op.add_column(
        "demand_request",
        sa.Column(
            "request_type",
            sa.String(length=32),
            server_default="GENERIC",
            nullable=False,
        ),
    )
    op.add_column(
        "demand_request",
        sa.Column(
            "execution_scope",
            sa.String(length=32),
            server_default="LEGACY",
            nullable=False,
        ),
    )
    op.add_column(
        "demand_request",
        sa.Column(
            "intent_version",
            sa.String(length=64),
            server_default="intent-v1",
            nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_demand_request_community_id_community",
        "demand_request",
        "community",
        ["community_id"],
        ["id"],
    )
    op.create_index(
        op.f("ix_demand_request_community_id"),
        "demand_request",
        ["community_id"],
    )
    op.create_index(
        op.f("ix_demand_request_request_type"),
        "demand_request",
        ["request_type"],
    )
    op.alter_column("demand_request", "request_type", server_default=None)
    op.alter_column("demand_request", "execution_scope", server_default=None)
    op.alter_column("demand_request", "intent_version", server_default=None)

    op.add_column("connection", sa.Column("community_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_connection_community_id_community",
        "connection",
        "community",
        ["community_id"],
        ["id"],
    )
    op.create_index(
        op.f("ix_connection_community_id"), "connection", ["community_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_connection_community_id"), table_name="connection")
    op.drop_constraint(
        "fk_connection_community_id_community", "connection", type_="foreignkey"
    )
    op.drop_column("connection", "community_id")
    op.drop_index(
        op.f("ix_demand_request_request_type"), table_name="demand_request"
    )
    op.drop_index(
        op.f("ix_demand_request_community_id"), table_name="demand_request"
    )
    op.drop_constraint(
        "fk_demand_request_community_id_community",
        "demand_request",
        type_="foreignkey",
    )
    op.drop_column("demand_request", "intent_version")
    op.drop_column("demand_request", "execution_scope")
    op.drop_column("demand_request", "request_type")
    op.drop_column("demand_request", "community_id")
