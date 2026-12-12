import uuid
from datetime import UTC, datetime

from sqlalchemy import JSON, CheckConstraint, Column, Index, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


class CommunityRoom(SQLModel, table=True):
    __tablename__ = "community_room"
    __table_args__ = (UniqueConstraint("community_id", "name"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    name: str = Field(max_length=128)
    room_type: str = Field(default="GENERAL", max_length=32, index=True)
    status: str = Field(default="ACTIVE", max_length=32, index=True)
    created_by: uuid.UUID = Field(foreign_key="user.id", index=True)
    next_message_seq: int = Field(default=0, ge=0)
    next_event_seq: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class CommunityMessage(SQLModel, table=True):
    __tablename__ = "community_message"
    __table_args__ = (
        UniqueConstraint("room_id", "seq"),
        UniqueConstraint("room_id", "sender_id", "client_message_id"),
        Index("ix_community_message_content_trgm", "content", postgresql_using="gin",
              postgresql_ops={"content": "gin_trgm_ops"}),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    room_id: uuid.UUID = Field(foreign_key="community_room.id", index=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    sender_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    seq: int = Field(ge=1)
    client_message_id: uuid.UUID = Field(index=True)
    payload_hash: str = Field(max_length=64)
    content: str = Field(sa_column=Column(Text, nullable=False))
    content_json: dict[str, object] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    reply_to_id: uuid.UUID | None = Field(
        default=None, foreign_key="community_message.id", index=True
    )
    edited_at: datetime | None = None
    deleted_at: datetime | None = None
    moderation_status: str = Field(default="VISIBLE", max_length=32, index=True)
    # USER, or TIROS_SUMMARY (written by Tiros at a member's request).
    kind: str = Field(default="USER", max_length=32)
    created_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class CommunityRoomEvent(SQLModel, table=True):
    __tablename__ = "community_room_event"
    __table_args__ = (UniqueConstraint("room_id", "seq"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    room_id: uuid.UUID = Field(foreign_key="community_room.id", index=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    seq: int = Field(ge=1)
    event_type: str = Field(max_length=64, index=True)
    message_id: uuid.UUID | None = Field(
        default=None, foreign_key="community_message.id", index=True
    )
    payload: dict[str, object] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    created_at: datetime = Field(default_factory=utc_now)


class MessageReadCursor(SQLModel, table=True):
    __tablename__ = "message_read_cursor"
    __table_args__ = (UniqueConstraint("room_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    room_id: uuid.UUID = Field(foreign_key="community_room.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    last_read_seq: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=utc_now)


class DirectConversation(SQLModel, table=True):
    __tablename__ = "direct_conversation"
    __table_args__ = (CheckConstraint(
        "(connection_id IS NOT NULL) <> (contact_id IS NOT NULL)",
        name="ck_direct_conversation_one_source",
    ),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    connection_id: uuid.UUID | None = Field(
        default=None, foreign_key="connection.id", unique=True, index=True
    )
    contact_id: uuid.UUID | None = Field(
        default=None, foreign_key="contact_relation.id", unique=True, index=True
    )
    status: str = Field(default="ACTIVE", max_length=32, index=True)
    next_message_seq: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class DirectReadCursor(SQLModel, table=True):
    __tablename__ = "direct_read_cursor"
    __table_args__ = (UniqueConstraint("conversation_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    conversation_id: uuid.UUID = Field(foreign_key="direct_conversation.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    last_read_seq: int = Field(default=0, ge=0)
    updated_at: datetime = Field(default_factory=utc_now)


class ContactRelation(SQLModel, table=True):
    __tablename__ = "contact_relation"
    __table_args__ = (UniqueConstraint("user_low_id", "user_high_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_low_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    user_high_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    requester_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    recipient_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(default="PENDING", max_length=24, index=True)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class DirectMessage(SQLModel, table=True):
    __tablename__ = "direct_message"
    __table_args__ = (
        UniqueConstraint("conversation_id", "seq"),
        UniqueConstraint("conversation_id", "sender_id", "client_message_id"),
        Index("ix_direct_message_content_trgm", "content", postgresql_using="gin",
              postgresql_ops={"content": "gin_trgm_ops"}),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    conversation_id: uuid.UUID = Field(foreign_key="direct_conversation.id", index=True)
    sender_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    seq: int = Field(ge=1)
    client_message_id: uuid.UUID = Field(index=True)
    payload_hash: str = Field(max_length=64)
    content: str = Field(sa_column=Column(Text, nullable=False))
    # A share card ({"type": "share", ...}); None for plain text.
    content_json: dict[str, object] | None = Field(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    reply_to_id: uuid.UUID | None = Field(default=None, foreign_key="direct_message.id")
    edited_at: datetime | None = None
    deleted_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class DirectConversationSetting(SQLModel, table=True):
    """One person's own settings for a direct conversation (synced across
    devices), like CommunityMemberSetting for groups."""

    __tablename__ = "direct_conversation_setting"
    __table_args__ = (UniqueConstraint("conversation_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    conversation_id: uuid.UUID = Field(foreign_key="direct_conversation.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    pinned: bool = Field(default=False)
    mute_mode: str = Field(default="NONE", max_length=16)
    hidden: bool = Field(default=False)
    updated_at: datetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class ContentReport(SQLModel, table=True):
    __tablename__ = "content_report"
    __table_args__ = (UniqueConstraint("reporter_id", "message_id", "reason_code"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    room_id: uuid.UUID = Field(foreign_key="community_room.id", index=True)
    message_id: uuid.UUID = Field(foreign_key="community_message.id", index=True)
    reporter_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    reason_code: str = Field(max_length=64, index=True)
    details: str | None = Field(default=None, max_length=2000)
    status: str = Field(default="OPEN", max_length=32, index=True)
    created_at: datetime = Field(default_factory=utc_now)


class ModerationAction(SQLModel, table=True):
    __tablename__ = "moderation_action"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    actor_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    target_user_id: uuid.UUID | None = Field(
        default=None, foreign_key="user.id", index=True
    )
    message_id: uuid.UUID | None = Field(
        default=None, foreign_key="community_message.id", index=True
    )
    action_type: str = Field(max_length=32, index=True)
    reason_code: str = Field(max_length=64)
    details: str | None = Field(default=None, max_length=2000)
    created_at: datetime = Field(default_factory=utc_now)


class CommunityMemberMute(SQLModel, table=True):
    __tablename__ = "community_member_mute"
    __table_args__ = (UniqueConstraint("community_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    community_id: uuid.UUID = Field(foreign_key="community.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    muted_by: uuid.UUID = Field(foreign_key="user.id", index=True)
    status: str = Field(default="ACTIVE", max_length=32, index=True)
    reason_code: str = Field(max_length=64)
    details: str | None = Field(default=None, max_length=2000)
    expires_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
