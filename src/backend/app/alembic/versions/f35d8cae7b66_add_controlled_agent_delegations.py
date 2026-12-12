"""add controlled agent delegations

Revision ID: f35d8cae7b66
Revises: e24c7b9d6a55
"""

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "f35d8cae7b66"
down_revision = "e24c7b9d6a55"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "agent_delegation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("requester_agent_owner_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_agent_owner_id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("purpose", sa.String(length=64), nullable=False),
        sa.Column("allowed_disclosure_fields", sa.JSON(), nullable=False),
        sa.Column("request_payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("max_rounds", sa.Integer(), nullable=False),
        sa.Column("current_round", sa.Integer(), nullable=False),
        sa.Column("token_budget", sa.Integer(), nullable=False),
        sa.Column("tokens_used", sa.Integer(), nullable=False),
        sa.Column("cost_budget", sa.Float(), nullable=False),
        sa.Column("cost_used", sa.Float(), nullable=False),
        sa.Column("expires_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("completed_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["candidate_id"], ["match_candidate.id"]),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["recipient_agent_owner_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["request_id"], ["demand_request.id"]),
        sa.ForeignKeyConstraint(["requester_agent_owner_id"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("requester_agent_owner_id", "idempotency_key"),
    )
    for column in (
        "candidate_id",
        "community_id",
        "recipient_agent_owner_id",
        "request_id",
        "requester_agent_owner_id",
        "status",
    ):
        op.create_index(
            op.f(f"ix_agent_delegation_{column}"), "agent_delegation", [column]
        )

    op.create_table(
        "agent_delegation_round",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("delegation_id", sa.Uuid(), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=False),
        sa.Column("input_hash", sa.String(length=64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column("estimated_cost", sa.Float(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["user.id"]),
        sa.ForeignKeyConstraint(["delegation_id"], ["agent_delegation.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("delegation_id", "round_no"),
    )
    op.create_index(
        op.f("ix_agent_delegation_round_actor_id"),
        "agent_delegation_round",
        ["actor_id"],
    )
    op.create_index(
        op.f("ix_agent_delegation_round_delegation_id"),
        "agent_delegation_round",
        ["delegation_id"],
    )


def downgrade() -> None:
    op.drop_table("agent_delegation_round")
    op.drop_table("agent_delegation")
