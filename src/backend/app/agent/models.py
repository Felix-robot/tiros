import uuid
from datetime import UTC, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import JSON, Column, Index, Text, UniqueConstraint, text
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


class Profile(SQLModel, table=True):
    __tablename__ = "profile"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", unique=True, index=True)
    headline: str | None = Field(default=None, max_length=255)
    bio: str | None = Field(default=None, sa_column=Column(Text))
    skills: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    location: str | None = Field(default=None, max_length=255)
    # Tiros personal page (产品文档包 4.2). ``cards`` holds the three boards
    # (doing / help_wanted / can_offer) validated by app.persona.schemas.
    cards: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False, default=dict)
    )
    cards_visibility: str = Field(default="PUBLIC", max_length=16)
    tags: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False, default=list)
    )
    featured_tags: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False, default=list)
    )
    version: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Offer(SQLModel, table=True):
    __tablename__ = "offer"
    __table_args__ = (
        UniqueConstraint(
            "owner_id", "idempotency_key", name="uq_offer_owner_idempotency"
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    community_id: uuid.UUID | None = Field(
        default=None, foreign_key="community.id", index=True
    )
    kind: str = Field(default="SERVICE", max_length=32, index=True)
    source: str = Field(default="MANUAL", max_length=32)
    projection_id: uuid.UUID | None = Field(
        default=None, foreign_key="community_profile_projection.id", index=True
    )
    idempotency_key: str | None = Field(default=None, max_length=128)
    payload_hash: str | None = Field(default=None, max_length=64)
    title: str = Field(max_length=255)
    description: str | None = Field(default=None, sa_column=Column(Text))
    tags: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    location: str | None = Field(default=None, max_length=255)
    remote_allowed: bool = Field(default=True)
    availability: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    capacity: int = Field(default=1, ge=0)
    status: str = Field(default="DRAFT", max_length=32, index=True)
    visibility_scope: str = Field(default="PRIVATE", max_length=32)
    circle_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    expires_at: datetime | None = None
    version: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Circle(SQLModel, table=True):
    __tablename__ = "circle"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(max_length=255, index=True)
    description: str | None = Field(default=None, sa_column=Column(Text))
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    community_id: uuid.UUID | None = Field(
        default=None, foreign_key="community.id", index=True
    )
    created_at: datetime = Field(default_factory=utc_now)


class CircleMembership(SQLModel, table=True):
    __tablename__ = "circle_membership"
    __table_args__ = (UniqueConstraint("circle_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    circle_id: uuid.UUID = Field(foreign_key="circle.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    role: str = Field(default="MEMBER", max_length=32)
    status: str = Field(default="ACTIVE", max_length=32)
    created_at: datetime = Field(default_factory=utc_now)


class VisibilityPolicy(SQLModel, table=True):
    __tablename__ = "visibility_policy"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    resource_type: str = Field(max_length=64, index=True)
    resource_id: uuid.UUID | None = Field(default=None, index=True)
    field_name: str = Field(default="*", max_length=128)
    scope: str = Field(default="PRIVATE", max_length=32)
    circle_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utc_now)


class DemandRequest(SQLModel, table=True):
    __tablename__ = "demand_request"
    __table_args__ = (
        UniqueConstraint(
            "owner_id",
            "idempotency_key",
            name="uq_demand_request_owner_idempotency",
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    community_id: uuid.UUID | None = Field(
        default=None, foreign_key="community.id", index=True
    )
    request_type: str = Field(default="GENERIC", max_length=32, index=True)
    execution_scope: str = Field(default="LEGACY", max_length=32)
    intent_version: str = Field(default="intent-v1", max_length=64)
    idempotency_key: str | None = Field(default=None, max_length=128)
    payload_hash: str | None = Field(default=None, max_length=64)
    status: str = Field(default="DRAFT", max_length=32, index=True)
    raw_text: str = Field(sa_column=Column(Text, nullable=False))
    goal: str = Field(max_length=500)
    required_tags: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    optional_tags: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    location: str | None = Field(default=None, max_length=255)
    remote_allowed: bool = Field(default=True)
    visibility_scope: str = Field(default="PRIVATE", max_length=32)
    circle_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    structured_data: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON)
    )
    version: int = Field(default=1, ge=1)
    confirmed_at: datetime | None = None
    expires_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class RequestVersion(SQLModel, table=True):
    __tablename__ = "request_version"
    __table_args__ = (UniqueConstraint("request_id", "version"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    request_id: uuid.UUID = Field(foreign_key="demand_request.id", index=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    version: int = Field(ge=1)
    snapshot: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    change_type: str = Field(max_length=32)
    created_at: datetime = Field(default_factory=utc_now)


class UserBlock(SQLModel, table=True):
    __tablename__ = "user_block"
    __table_args__ = (UniqueConstraint("blocker_id", "blocked_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    blocker_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    blocked_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class MatchRun(SQLModel, table=True):
    __tablename__ = "match_run"
    __table_args__ = (UniqueConstraint("owner_id", "idempotency_key"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    request_id: uuid.UUID = Field(foreign_key="demand_request.id", index=True)
    request_version: int = Field(ge=1)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    idempotency_key: str = Field(max_length=128)
    status: str = Field(default="QUEUED", max_length=32, index=True)
    algorithm_version: str = Field(default="rules-v1.0.0", max_length=64)
    request_snapshot: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    config_snapshot: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    candidate_count: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None


class MatchRunEvent(SQLModel, table=True):
    __tablename__ = "match_run_event"
    __table_args__ = (UniqueConstraint("match_run_id", "seq"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    match_run_id: uuid.UUID = Field(foreign_key="match_run.id", index=True)
    seq: int = Field(ge=1)
    event_type: str = Field(max_length=64, index=True)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utc_now)


class MatchCandidate(SQLModel, table=True):
    __tablename__ = "match_candidate"
    __table_args__ = (UniqueConstraint("match_run_id", "offer_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    match_run_id: uuid.UUID = Field(foreign_key="match_run.id", index=True)
    offer_id: uuid.UUID = Field(foreign_key="offer.id", index=True)
    candidate_owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    rank: int = Field(ge=1)
    sources: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    features: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    score: float = Field(ge=0)
    reasons: list[dict[str, str]] = Field(default_factory=list, sa_column=Column(JSON))
    evidence_snapshot: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utc_now)


class Connection(SQLModel, table=True):
    __tablename__ = "connection"
    __table_args__ = (
        UniqueConstraint("requester_id", "idempotency_key"),
        UniqueConstraint("request_id", "offer_id", "requester_id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID | None = Field(
        default=None, foreign_key="community.id", index=True
    )
    request_id: uuid.UUID = Field(foreign_key="demand_request.id", index=True)
    offer_id: uuid.UUID = Field(foreign_key="offer.id", index=True)
    match_run_id: uuid.UUID = Field(foreign_key="match_run.id", index=True)
    candidate_id: uuid.UUID = Field(foreign_key="match_candidate.id", index=True)
    requester_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    recipient_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    idempotency_key: str = Field(max_length=128)
    status: str = Field(default="PENDING", max_length=32, index=True)
    initial_message: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ConnectionMessage(SQLModel, table=True):
    __tablename__ = "connection_message"
    __table_args__ = (
        UniqueConstraint("connection_id", "sender_id", "client_message_id"),
        Index("ix_connection_message_history", "connection_id", "created_at", "id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    connection_id: uuid.UUID = Field(foreign_key="connection.id")
    sender_id: uuid.UUID = Field(foreign_key="user.id")
    client_message_id: uuid.UUID
    body: str = Field(sa_column=Column(Text, nullable=False))
    created_at: datetime = Field(default_factory=utc_now)


class ConnectionReadCursor(SQLModel, table=True):
    """How far one side of a matching chat has read (by message time)."""

    __tablename__ = "connection_read_cursor"
    __table_args__ = (UniqueConstraint("connection_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    connection_id: uuid.UUID = Field(foreign_key="connection.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    last_read_message_id: uuid.UUID | None = None
    last_read_at: datetime | None = None
    updated_at: datetime = Field(default_factory=utc_now)


class AgentDelegation(SQLModel, table=True):
    __tablename__ = "agent_delegation"
    __table_args__ = (UniqueConstraint("requester_agent_owner_id", "idempotency_key"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    request_id: uuid.UUID = Field(foreign_key="demand_request.id", index=True)
    candidate_id: uuid.UUID = Field(foreign_key="match_candidate.id", index=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    requester_agent_owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    recipient_agent_owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    idempotency_key: str = Field(max_length=128)
    purpose: str = Field(max_length=64)
    allowed_disclosure_fields: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    request_payload: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    status: str = Field(default="PENDING", max_length=32, index=True)
    max_rounds: int = Field(default=1, ge=1, le=5)
    current_round: int = Field(default=0, ge=0)
    token_budget: int = Field(default=2000, ge=1)
    tokens_used: int = Field(default=0, ge=0)
    cost_budget: float = Field(default=0.05, ge=0)
    cost_used: float = Field(default=0, ge=0)
    expires_at: datetime
    created_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None
    version: int = Field(default=1, ge=1)


class AgentDelegationRound(SQLModel, table=True):
    __tablename__ = "agent_delegation_round"
    __table_args__ = (UniqueConstraint("delegation_id", "round_no"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    delegation_id: uuid.UUID = Field(foreign_key="agent_delegation.id", index=True)
    round_no: int = Field(ge=1)
    actor_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    input_hash: str = Field(max_length=64)
    result: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    token_count: int = Field(ge=0)
    estimated_cost: float = Field(ge=0)
    created_at: datetime = Field(default_factory=utc_now)


class InteractionEvent(SQLModel, table=True):
    __tablename__ = "interaction_event"
    __table_args__ = (UniqueConstraint("actor_id", "idempotency_key"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    actor_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    idempotency_key: str = Field(max_length=128)
    event_type: str = Field(max_length=64, index=True)
    request_id: uuid.UUID | None = Field(default=None, index=True)
    offer_id: uuid.UUID | None = Field(default=None, index=True)
    match_run_id: uuid.UUID | None = Field(default=None, index=True)
    candidate_id: uuid.UUID | None = Field(default=None, index=True)
    connection_id: uuid.UUID | None = Field(default=None, index=True)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    occurred_at: datetime = Field(default_factory=utc_now)


class SearchEmbedding(SQLModel, table=True):
    __tablename__ = "search_embedding"
    __table_args__ = (
        UniqueConstraint("resource_type", "resource_id", "text_hash", "model_version"),
        Index(
            "ix_search_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    resource_type: str = Field(max_length=32, index=True)
    resource_id: uuid.UUID = Field(index=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    text_hash: str = Field(max_length=64, index=True)
    model_version: str = Field(max_length=128)
    template_version: str = Field(max_length=64)
    embedding: list[float] = Field(sa_column=Column(Vector(1024), nullable=False))
    created_at: datetime = Field(default_factory=utc_now)


class ModelInferenceMetric(SQLModel, table=True):
    __tablename__ = "model_inference_metric"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    model_type: str = Field(max_length=32, index=True)
    model_version: str = Field(max_length=128)
    status: str = Field(max_length=32, index=True)
    latency_ms: int = Field(ge=0)
    batch_size: int = Field(default=1, ge=1)
    fallback_used: bool = Field(default=False)
    error_code: str | None = Field(default=None, max_length=64)
    created_at: datetime = Field(default_factory=utc_now)


class RequestPatchProposal(SQLModel, table=True):
    __tablename__ = "request_patch_proposal"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    request_id: uuid.UUID = Field(foreign_key="demand_request.id", index=True)
    base_version: int = Field(ge=1)
    feedback_text: str = Field(sa_column=Column(Text, nullable=False))
    patch: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    status: str = Field(default="PENDING", max_length=32, index=True)
    created_at: datetime = Field(default_factory=utc_now)
    decided_at: datetime | None = None


class OutboxEvent(SQLModel, table=True):
    __tablename__ = "outbox_event"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    aggregate_type: str = Field(max_length=64, index=True)
    aggregate_id: uuid.UUID = Field(index=True)
    event_type: str = Field(max_length=128, index=True)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    status: str = Field(default="PENDING", max_length=32, index=True)
    created_at: datetime = Field(default_factory=utc_now)
    published_at: datetime | None = None


class AgentPreference(SQLModel, table=True):
    __tablename__ = "agent_preference"

    owner_id: uuid.UUID = Field(foreign_key="user.id", primary_key=True)
    communication_style: str = Field(default="", max_length=600)
    use_memory: bool = True
    use_public_tags: bool = True
    # The user's name for their agent and its look ({shape, color, material,
    # hat}; allowed keys in app.agent.schemas.AgentLook).
    agent_name: str | None = Field(default=None, max_length=20)
    agent_look: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    version: int = Field(default=1, ge=1)
    updated_at: datetime = Field(default_factory=utc_now)


class AgentSession(SQLModel, table=True):
    __tablename__ = "agent_session"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(default="ACTIVE", max_length=32, index=True)
    title: str | None = Field(default=None, max_length=255)
    summary: str | None = Field(default=None, sa_column=Column(Text))
    summary_version: int = Field(default=0, ge=0)
    last_message_seq: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)
    last_active_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class AgentSessionSummary(SQLModel, table=True):
    __tablename__ = "agent_session_summary"
    __table_args__ = (UniqueConstraint("session_id", "version"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    session_id: uuid.UUID = Field(foreign_key="agent_session.id", index=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    version: int = Field(ge=1)
    from_seq: int = Field(ge=1)
    to_seq: int = Field(ge=1)
    summary: str = Field(sa_column=Column(Text, nullable=False))
    generator_version: str = Field(max_length=64)
    created_at: datetime = Field(default_factory=utc_now)


class AgentMessage(SQLModel, table=True):
    __tablename__ = "agent_message"
    __table_args__ = (
        UniqueConstraint("session_id", "seq"),
        UniqueConstraint("session_id", "client_message_id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    session_id: uuid.UUID = Field(foreign_key="agent_session.id", index=True)
    run_id: uuid.UUID | None = Field(default=None, index=True)
    client_message_id: uuid.UUID | None = Field(default=None, index=True)
    seq: int = Field(ge=1)
    role: str = Field(max_length=32)
    content: str = Field(sa_column=Column(Text, nullable=False))
    content_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utc_now)


class AiTokenUsage(SQLModel, table=True):
    """Model tokens spent outside agent runs (profile insights). Counted in
    the daily token budgets together with AgentRun tokens."""

    __tablename__ = "ai_token_usage"
    __table_args__ = (Index("ix_ai_token_usage_user_created", "user_id", "created_at"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id")
    source: str = Field(max_length=32)
    tokens: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now, index=True)


class AgentRun(SQLModel, table=True):
    __tablename__ = "agent_run"
    # Daily usage caps sum tokens over today's runs (app.agent.quota).
    __table_args__ = (Index("ix_agent_run_started_at", "started_at"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    session_id: uuid.UUID = Field(foreign_key="agent_session.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(default="RECEIVED", max_length=32, index=True)
    agent_definition_version: str = Field(default="personal-agent-v1", max_length=64)
    model_provider: str = Field(default="fake", max_length=64)
    model_name: str = Field(default="deterministic-test", max_length=128)
    current_step_no: int = Field(default=0, ge=0)
    checkpoint: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    waiting_reason: str | None = Field(default=None, max_length=64)
    model_calls: int = Field(default=0, ge=0)
    tool_calls: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    estimated_cost: float = Field(default=0, ge=0)
    max_model_calls: int = Field(default=8, ge=1)
    max_tool_calls: int = Field(default=12, ge=1)
    max_total_tokens: int = Field(default=32_000, ge=1)
    max_estimated_cost: float = Field(default=1.0, ge=0)
    deadline_at: datetime | None = None
    trace_id: str | None = Field(default=None, max_length=64)
    started_at: datetime = Field(default_factory=utc_now)
    completed_at: datetime | None = None
    version: int = Field(default=1, ge=1)


class AgentStep(SQLModel, table=True):
    __tablename__ = "agent_step"
    __table_args__ = (UniqueConstraint("run_id", "step_no"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    run_id: uuid.UUID = Field(foreign_key="agent_run.id", index=True)
    step_no: int = Field(ge=1)
    event_type: str = Field(max_length=128, index=True)
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utc_now)


class AgentToolCall(SQLModel, table=True):
    __tablename__ = "agent_tool_call"
    __table_args__ = (UniqueConstraint("run_id", "idempotency_key"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    run_id: uuid.UUID = Field(foreign_key="agent_run.id", index=True)
    step_no: int = Field(ge=1)
    tool_name: str = Field(max_length=128, index=True)
    tool_version: str = Field(default="1", max_length=32)
    risk_level: str = Field(max_length=16)
    arguments: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    arguments_hash: str = Field(max_length=64)
    permission_snapshot: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON)
    )
    idempotency_key: str = Field(max_length=128)
    status: str = Field(default="PENDING", max_length=32, index=True)
    result: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    error_code: str | None = Field(default=None, max_length=64)
    started_at: datetime | None = None
    completed_at: datetime | None = None


class AgentApproval(SQLModel, table=True):
    __tablename__ = "agent_approval"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    run_id: uuid.UUID = Field(foreign_key="agent_run.id", index=True)
    tool_call_id: uuid.UUID = Field(foreign_key="agent_tool_call.id", unique=True)
    action_type: str = Field(max_length=64, index=True)
    display_summary: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    arguments_hash: str = Field(max_length=64)
    status: str = Field(default="PENDING", max_length=32, index=True)
    decided_by: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    decision_reason: str | None = Field(default=None, sa_column=Column(Text))
    expires_at: datetime
    decided_at: datetime | None = None
    version: int = Field(default=1, ge=1)


class PaShare(SQLModel, table=True):
    __tablename__ = "pa_share"
    __table_args__ = (
        UniqueConstraint("owner_id", "request_id", name="uq_pa_share_request"),
        Index(
            "uq_pa_share_general",
            "owner_id",
            unique=True,
            postgresql_where=text("request_id IS NULL"),
            sqlite_where=text("request_id IS NULL"),
        ),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    request_id: uuid.UUID | None = Field(default=None, foreign_key="demand_request.id")
    display_name: str = Field(max_length=60)
    tone: int = Field(default=0)
    window_started_at: datetime = Field(default_factory=utc_now)
    window_count: int = Field(default=0)


class MemoryProposal(SQLModel, table=True):
    __tablename__ = "memory_proposal"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    session_id: uuid.UUID | None = Field(default=None, foreign_key="agent_session.id")
    run_id: uuid.UUID | None = Field(default=None, foreign_key="agent_run.id")
    proposal_type: str = Field(default="PROFILE_PATCH", max_length=64)
    content: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    source_type: str = Field(default="AGENT", max_length=32)
    source_id: uuid.UUID | None = None
    source_message_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    confidence: float = Field(default=1, ge=0, le=1)
    subject_type: str = Field(default="SELF", max_length=32)
    subject_id: uuid.UUID | None = None
    visibility_scope: str = Field(default="PRIVATE", max_length=32)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    conflict_memory_ids: list[str] = Field(default_factory=list, sa_column=Column(JSON))
    status: str = Field(default="PENDING", max_length=32, index=True)
    created_at: datetime = Field(default_factory=utc_now)
    decided_at: datetime | None = None


class MemoryItem(SQLModel, table=True):
    __tablename__ = "memory_item"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    memory_type: str = Field(max_length=32, index=True)
    subject_type: str = Field(default="SELF", max_length=32)
    subject_id: uuid.UUID | None = Field(default=None, index=True)
    content: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    source_type: str = Field(max_length=32)
    source_id: uuid.UUID | None = None
    confidence: float = Field(default=1, ge=0, le=1)
    confirmation_status: str = Field(default="CONFIRMED", max_length=32)
    visibility_scope: str = Field(default="PRIVATE", max_length=32)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class AssistantArtifact(SQLModel, table=True):
    __tablename__ = "assistant_artifact"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    connection_id: uuid.UUID | None = Field(default=None, foreign_key="connection.id")
    artifact_type: str = Field(max_length=32, index=True)
    status: str = Field(default="DRAFT", max_length=32, index=True)
    content: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    evidence: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON))
    contains_contact_data: bool = Field(default=False)
    generator_version: str = Field(default="template-v1", max_length=64)
    created_at: datetime = Field(default_factory=utc_now)
    confirmed_at: datetime | None = None


class OutcomeFollowup(SQLModel, table=True):
    __tablename__ = "outcome_followup"
    __table_args__ = (UniqueConstraint("connection_id", "owner_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    connection_id: uuid.UUID = Field(foreign_key="connection.id", index=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(default="PENDING", max_length=32, index=True)
    outcome: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, sa_column=Column(Text))
    due_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)


class JudgmentSet(SQLModel, table=True):
    __tablename__ = "judgment_set"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    version: str = Field(max_length=64, unique=True, index=True)
    status: str = Field(default="FROZEN", max_length=32, index=True)
    cases: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    content_hash: str = Field(max_length=64, unique=True)
    created_by: uuid.UUID = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class OfflineEvaluationRun(SQLModel, table=True):
    __tablename__ = "offline_evaluation_run"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    judgment_set_id: uuid.UUID = Field(foreign_key="judgment_set.id", index=True)
    algorithm_version: str = Field(max_length=64, index=True)
    baseline_version: str = Field(max_length=64)
    config_hash: str = Field(max_length=64, index=True)
    baseline_metrics: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    candidate_metrics: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    slice_metrics: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    passed: bool = Field(index=True)
    created_by: uuid.UUID = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class ExperimentAssignment(SQLModel, table=True):
    __tablename__ = "experiment_assignment"
    __table_args__ = (UniqueConstraint("experiment_key", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    experiment_key: str = Field(max_length=64, index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    variant: str = Field(max_length=32, index=True)
    assigned_at: datetime = Field(default_factory=utc_now)


class RankingTrainingDataset(SQLModel, table=True):
    __tablename__ = "ranking_training_dataset"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    version: str = Field(max_length=64, unique=True, index=True)
    feature_schema_version: str = Field(max_length=64, index=True)
    feature_schema_hash: str = Field(max_length=64, index=True)
    content_hash: str = Field(max_length=64, unique=True)
    cutoff_at: datetime = Field(index=True)
    row_count: int = Field(ge=0)
    query_count: int = Field(ge=0)
    positive_count: int = Field(ge=0)
    rows: list[dict[str, Any]] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    created_by: uuid.UUID = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class RankingModelVersion(SQLModel, table=True):
    __tablename__ = "ranking_model_version"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    version: str = Field(max_length=64, unique=True, index=True)
    training_dataset_id: uuid.UUID = Field(
        foreign_key="ranking_training_dataset.id", index=True
    )
    feature_schema_version: str = Field(max_length=64)
    feature_schema_hash: str = Field(max_length=64)
    artifact_uri: str = Field(max_length=1024)
    artifact_hash: str = Field(max_length=64)
    mlflow_run_id: str = Field(max_length=128, unique=True, index=True)
    mlflow_model_version: str | None = Field(default=None, max_length=64)
    parameters: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    metrics: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    slice_metrics: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    gate_status: str = Field(default="PENDING", max_length=32, index=True)
    status: str = Field(default="STAGED", max_length=32, index=True)
    created_by: uuid.UUID = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class RankingDeployment(SQLModel, table=True):
    __tablename__ = "ranking_deployment"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    environment: str = Field(default="production", max_length=32, unique=True)
    mode: str = Field(default="RULES", max_length=32, index=True)
    active_model_id: uuid.UUID | None = Field(
        default=None, foreign_key="ranking_model_version.id", index=True
    )
    traffic_percentage: int = Field(default=0, ge=0, le=100)
    version: int = Field(default=1, ge=1)
    updated_by: uuid.UUID = Field(foreign_key="user.id", index=True)
    updated_at: datetime = Field(default_factory=utc_now)


class RankingDeploymentEvent(SQLModel, table=True):
    __tablename__ = "ranking_deployment_event"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    deployment_id: uuid.UUID = Field(foreign_key="ranking_deployment.id", index=True)
    action: str = Field(max_length=32, index=True)
    from_state: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    to_state: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    reason: str = Field(max_length=500)
    actor_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class AgentDefinition(SQLModel, table=True):
    __tablename__ = "agent_definition"
    __table_args__ = (UniqueConstraint("name", "version"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    name: str = Field(default="personal-agent", max_length=64, index=True)
    version: str = Field(max_length=64)
    status: str = Field(default="DRAFT", max_length=32, index=True)
    prompt_version: str = Field(max_length=64)
    tool_schema_hash: str = Field(max_length=64)
    model_settings: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    policy_config: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utc_now)
    published_at: datetime | None = None


class AgentDefinitionEvaluation(SQLModel, table=True):
    __tablename__ = "agent_definition_evaluation"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    definition_id: uuid.UUID = Field(foreign_key="agent_definition.id", index=True)
    suite_version: str = Field(max_length=64)
    safety_passed: bool
    tool_accuracy: float = Field(ge=0, le=1)
    task_completion_rate: float = Field(ge=0, le=1)
    metrics: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON))
    passed: bool
    created_at: datetime = Field(default_factory=utc_now)
