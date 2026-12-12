from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.core.json_limits import ClientJson

VisibilityScope = Literal["PUBLIC", "PRIVATE", "SELECTED_CIRCLES", "COMMUNITY"]


class ProfileUpsert(BaseModel):
    headline: str | None = Field(default=None, max_length=255)
    bio: str | None = Field(default=None, max_length=5000)
    skills: list[str] = Field(default_factory=list, max_length=100)
    location: str | None = Field(default=None, max_length=255)


class ProfilePublic(ProfileUpsert):
    id: UUID
    version: int
    created_at: datetime
    updated_at: datetime


class OfferCreate(BaseModel):
    community_id: UUID | None = None
    kind: Literal["CAPABILITY", "SERVICE"] = "SERVICE"
    source: Literal["MANUAL", "AGENT_PROPOSAL", "PROFILE_PROJECTION"] = "MANUAL"
    projection_id: UUID | None = None
    title: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    tags: list[str] = Field(default_factory=list, max_length=100)
    location: str | None = Field(default=None, max_length=255)
    remote_allowed: bool = True
    availability: ClientJson = Field(default_factory=dict)
    capacity: int = Field(default=1, ge=0, le=10_000)
    visibility_scope: VisibilityScope = "PRIVATE"
    circle_ids: list[UUID] = Field(default_factory=list, max_length=100)
    expires_at: datetime | None = None


class OfferUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    tags: list[str] | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=255)
    remote_allowed: bool | None = None
    availability: ClientJson | None = None
    capacity: int | None = Field(default=None, ge=0, le=10_000)
    visibility_scope: VisibilityScope | None = None
    circle_ids: list[UUID] | None = Field(default=None, max_length=100)
    expires_at: datetime | None = None


class OfferPublic(BaseModel):
    id: UUID
    community_id: UUID | None
    kind: str
    source: str
    projection_id: UUID | None
    title: str
    description: str | None
    tags: list[str]
    location: str | None
    remote_allowed: bool
    availability: dict[str, Any]
    capacity: int
    status: str
    visibility_scope: str
    circle_ids: list[str]
    expires_at: datetime | None
    version: int
    created_at: datetime
    updated_at: datetime


class CircleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = Field(default=None, max_length=5000)


class CircleMemberAdd(BaseModel):
    user_id: UUID


class CirclePublic(BaseModel):
    id: UUID
    name: str
    description: str | None
    owner_id: UUID
    member_count: int
    created_at: datetime


class RequestCreate(BaseModel):
    community_id: UUID | None = None
    request_type: Literal["GENERIC", "PERSON", "SERVICE", "ACTIVITY_PARTNER"] = (
        "GENERIC"
    )
    execution_scope: Literal["LEGACY", "PRIVATE_SEARCH", "COMMUNITY_POST"] = (
        "LEGACY"
    )
    intent_version: str = Field(default="intent-v1", max_length=64)
    raw_text: str = Field(min_length=1, max_length=10_000)
    goal: str = Field(min_length=1, max_length=500)
    required_tags: list[str] = Field(default_factory=list, max_length=100)
    optional_tags: list[str] = Field(default_factory=list, max_length=100)
    location: str | None = Field(default=None, max_length=255)
    remote_allowed: bool = True
    visibility_scope: VisibilityScope = "PRIVATE"
    circle_ids: list[UUID] = Field(default_factory=list, max_length=100)
    expires_at: datetime | None = None


class RequestUpdate(BaseModel):
    raw_text: str | None = Field(default=None, min_length=1, max_length=10_000)
    goal: str | None = Field(default=None, min_length=1, max_length=500)
    required_tags: list[str] | None = Field(default=None, max_length=100)
    optional_tags: list[str] | None = Field(default=None, max_length=100)
    location: str | None = Field(default=None, max_length=255)
    remote_allowed: bool | None = None
    visibility_scope: VisibilityScope | None = None
    circle_ids: list[UUID] | None = Field(default=None, max_length=100)
    expires_at: datetime | None = None


class RequestPublic(BaseModel):
    id: UUID
    community_id: UUID | None
    request_type: str
    execution_scope: str
    intent_version: str
    status: str
    raw_text: str
    goal: str
    required_tags: list[str]
    optional_tags: list[str]
    location: str | None
    remote_allowed: bool
    visibility_scope: str
    circle_ids: list[str]
    expires_at: datetime | None
    version: int
    confirmed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class RequestFeedback(BaseModel):
    feedback: str = Field(min_length=1, max_length=2000)


class RequestPatchProposalPublic(BaseModel):
    id: UUID
    request_id: UUID
    base_version: int
    feedback_text: str
    patch: dict[str, Any]
    status: str
    created_at: datetime
    decided_at: datetime | None


class MatchRunEventPublic(BaseModel):
    seq: int
    event_type: str
    payload: dict[str, Any]
    created_at: datetime


class MatchRunPublic(BaseModel):
    id: UUID
    request_id: UUID
    request_version: int
    status: str
    algorithm_version: str
    candidate_count: int
    created_at: datetime
    completed_at: datetime | None


class RequestPatchApplyResult(BaseModel):
    proposal: RequestPatchProposalPublic
    request: RequestPublic | None = None
    match_run: MatchRunPublic | None = None


class CandidateReason(BaseModel):
    code: str
    text: str


class MatchCandidatePublic(BaseModel):
    candidate_id: UUID
    offer_id: UUID
    rank: int
    title: str
    description: str | None
    tags: list[str]
    location: str | None
    reasons: list[CandidateReason]
    can_invite: bool = True
    # Who offers it. Only when their page is PUBLIC and recommend_visible and
    # neither side blocked the other; otherwise all null.
    user_id: UUID | None = None
    display_name: str | None = None
    handle: str | None = None
    avatar_media_id: UUID | None = None
    headline: str | None = None
    institution: str | None = None


class MatchResultsPublic(BaseModel):
    match_run_id: UUID
    algorithm_version: str
    items: list[MatchCandidatePublic]
    next_cursor: str | None
    has_more: bool


class MatchExposureItem(BaseModel):
    candidate_id: UUID
    position: int = Field(ge=1, le=1000)


class MatchExposureCreate(BaseModel):
    items: list[MatchExposureItem] = Field(min_length=1, max_length=100)


class MatchExposureReceipt(BaseModel):
    recorded: int


class ConnectionCreate(BaseModel):
    request_id: UUID
    candidate_id: UUID
    match_run_id: UUID
    initial_message: str = Field(min_length=1, max_length=5000)


class ConnectionPublic(BaseModel):
    id: UUID
    community_id: UUID | None
    request_id: UUID
    offer_id: UUID
    match_run_id: UUID
    candidate_id: UUID
    requester_id: UUID
    recipient_id: UUID
    status: str
    initial_message: str
    created_at: datetime
    updated_at: datetime
    request_title: str | None = None


class CandidateChat(BaseModel):
    title: str
    request_id: UUID
    match_run_id: UUID
    connection_id: UUID | None
    pa_share_id: UUID | None = None
    can_invite: bool = False


class ConnectionPeer(BaseModel):
    """The other person in a matching chat. Name falls back to the account
    name; handle and avatar only from a PUBLIC page."""

    peer_user_id: UUID
    peer_display_name: str
    peer_handle: str | None = None
    peer_avatar_media_id: UUID | None = None


class ConnectionChatSummary(ConnectionPeer):
    id: UUID
    title: str
    latest_message: str
    updated_at: datetime
    unread_count: int = 0


class ConnectionMessageCreate(BaseModel):
    client_message_id: UUID
    body: str = Field(min_length=1, max_length=5000)

    @field_validator("body", mode="before")
    @classmethod
    def trim_body(cls, body: object) -> object:
        return body.strip() if isinstance(body, str) else body


class ConnectionMessagePublic(BaseModel):
    id: UUID
    sender_id: UUID
    body: str
    created_at: datetime


class ConnectionChat(ConnectionPeer):
    id: UUID
    title: str
    status: str
    requester_id: UUID
    candidate_id: UUID
    messages: list[ConnectionMessagePublic]
    older_than: UUID | None
    unread_count: int = 0


class ConnectionReadCursorUpdate(BaseModel):
    # A message id from GET /connections/{id}/messages (the first message,
    # the invitation, has the connection's id).
    last_read_message_id: UUID


class ConnectionReadCursorPublic(BaseModel):
    connection_id: UUID
    user_id: UUID
    last_read_message_id: UUID | None
    last_read_at: datetime | None
    unread_count: int


class BlockCreate(BaseModel):
    user_id: UUID
