import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, Column, Index, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


class Community(SQLModel, table=True):
    __tablename__ = "community"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    slug: str = Field(unique=True, index=True, max_length=64)
    name: str = Field(max_length=255, index=True)
    kind: str = Field(default="GROUP", max_length=32, index=True)
    description: str | None = Field(default=None, max_length=5000)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(default="ACTIVE", max_length=32, index=True)
    join_policy: str = Field(default="INVITE_ONLY", max_length=32)
    # Tiros MVP: hard member ceiling checked inside the join transaction.
    max_members: int = Field(default=500, ge=1)
    invite_policy: str = Field(default="ADMINS", max_length=16)
    history_visible_to_new_members: bool = Field(default=True)
    allow_tiros: bool = Field(default=True)
    profile_policy: dict[str, object] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class CommunityMembership(SQLModel, table=True):
    __tablename__ = "community_membership"
    __table_args__ = (UniqueConstraint("community_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    role: str = Field(default="MEMBER", max_length=32, index=True)
    status: str = Field(default="ACTIVE", max_length=32, index=True)
    joined_via_invite_id: uuid.UUID | None = Field(
        default=None, foreign_key="community_invite.id", index=True
    )
    joined_at: datetime | None = Field(default_factory=utc_now)
    left_at: datetime | None = None
    banned_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class CommunityMemberSetting(SQLModel, table=True):
    __tablename__ = "community_member_setting"
    __table_args__ = (UniqueConstraint("community_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    alias: str = Field(default="", max_length=30)
    nickname: str = Field(default="", max_length=20)
    pinned: bool = Field(default=False)
    mute_mode: str = Field(default="NONE", max_length=16)
    hidden: bool = Field(default=False)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class CommunityInvite(SQLModel, table=True):
    __tablename__ = "community_invite"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    created_by: uuid.UUID = Field(foreign_key="user.id", index=True)
    source: str = Field(default="DIRECT", max_length=64, index=True)
    token_hash: str = Field(unique=True, index=True, max_length=64)
    # Tiros MVP 6-character join code (A-Z/2-9 without 0/O/1/I). Legacy
    # long-token invites keep ``code`` NULL. Codes are short by product design
    # and are shown to every member, so they are stored in plain text; brute
    # force is handled by InviteCodeAttempt rate limiting.
    code: str | None = Field(default=None, unique=True, index=True, max_length=16)
    default_role: str = Field(default="MEMBER", max_length=32)
    status: str = Field(default="ACTIVE", max_length=32, index=True)
    max_uses: int = Field(default=1, ge=1)
    used_count: int = Field(default=0, ge=0)
    expires_at: datetime
    allowed_email_domains: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(default_factory=utc_now)
    revoked_at: datetime | None = None
    # ACTIVE | REVOKED | EXPIRED | EXHAUSTED. Only one code per community may be
    # ACTIVE; the service rotates it inside a locked transaction.
    retired_at: datetime | None = None
    version: int = Field(default=1, ge=1)


class InviteCodeAttempt(SQLModel, table=True):
    """Append-only log used to throttle invite-code guessing.

    ``scope_key`` is a SHA-256 of ``user:<id>``, ``ip:<address>`` or
    ``device:<id>``; raw IPs and device ids are never stored.
    """

    __tablename__ = "invite_code_attempt"
    __table_args__ = (
        Index("ix_invite_code_attempt_scope_time", "scope_key", "created_at"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    scope_key: str = Field(max_length=64)
    succeeded: bool = Field(default=False)
    created_at: datetime = Field(default_factory=utc_now)


class CommunityInviteRedemption(SQLModel, table=True):
    __tablename__ = "community_invite_redemption"
    __table_args__ = (
        UniqueConstraint("invite_id", "user_id"),
        UniqueConstraint("user_id", "idempotency_key"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    invite_id: uuid.UUID = Field(foreign_key="community_invite.id", index=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    membership_id: uuid.UUID = Field(foreign_key="community_membership.id")
    idempotency_key: str = Field(max_length=128)
    redeemed_at: datetime = Field(default_factory=utc_now)


class CommunityJoinRequest(SQLModel, table=True):
    __tablename__ = "community_join_request"
    __table_args__ = (UniqueConstraint("community_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    invite_id: uuid.UUID = Field(foreign_key="community_invite.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(default="PENDING", max_length=24, index=True)
    decided_by: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class CommunityProfileProjection(SQLModel, table=True):
    __tablename__ = "community_profile_projection"
    __table_args__ = (UniqueConstraint("community_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(default="DRAFT", max_length=32, index=True)
    headline: str | None = Field(default=None, max_length=255)
    bio: str | None = Field(default=None, max_length=5000)
    skills: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    interests: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    availability: dict[str, object] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    location_scope: dict[str, object] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    shared_fields: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    approved_summary: str | None = Field(default=None, max_length=5000)
    source_profile_version: int | None = Field(default=None, ge=1)
    source_memory_ids: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    consent_version: int = Field(default=1, ge=1)
    valid_until: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    revoked_at: datetime | None = None
    version: int = Field(default=1, ge=1)


class CommunityProfileProjectionVersion(SQLModel, table=True):
    __tablename__ = "community_profile_projection_version"
    __table_args__ = (UniqueConstraint("projection_id", "version"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    projection_id: uuid.UUID = Field(
        foreign_key="community_profile_projection.id", index=True
    )
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    version: int = Field(ge=1)
    change_type: str = Field(max_length=32)
    snapshot: dict[str, object] = Field(sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utc_now)


class CommunityBrief(SQLModel, table=True):
    """项目说明: one per community, written by the owner and moderators."""

    __tablename__ = "community_brief"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", unique=True, index=True)
    goal: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    roles_needed: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    requirements: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    progress: str = Field(default="", sa_column=Column(Text, nullable=False, server_default=""))
    links: list[dict[str, str]] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    updated_by: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)
    # Saved from a Tiro draft (shown as 「AI 辅助生成」, AI 生成内容标识办法).
    ai_assisted: bool = Field(default=False, sa_column_kwargs={"server_default": "0"})
