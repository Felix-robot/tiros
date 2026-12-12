import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

from app.core.json_limits import bounded_json
from app.messaging.share import clean_group_json
from app.stickers.messages import clean_sticker_json, validate_direct_json


class RoomCreate(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    room_type: Literal["GENERAL", "ANNOUNCEMENT", "TOPIC"] = "GENERAL"


class RoomPublic(BaseModel):
    id: uuid.UUID
    community_id: uuid.UUID
    name: str
    room_type: str
    status: str
    created_by: uuid.UUID
    next_message_seq: int
    created_at: datetime
    version: int


class MessageCreate(BaseModel):
    client_message_id: uuid.UUID
    content: str = Field(min_length=1, max_length=10_000)
    content_json: Annotated[
        dict[str, object], AfterValidator(bounded_json), AfterValidator(clean_group_json),
        AfterValidator(clean_sticker_json),
    ] = Field(default_factory=dict)
    reply_to_id: uuid.UUID | None = None


class MessageUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=10_000)
    expected_version: int = Field(ge=1)


class MessageAttachmentPublic(BaseModel):
    id: uuid.UUID
    filename: str
    mime_type: str
    size_bytes: int


class CommunityFilePublic(MessageAttachmentPublic):
    message_id: uuid.UUID
    room_id: uuid.UUID
    created_at: datetime


class CommunityFilePage(BaseModel):
    items: list[CommunityFilePublic]
    next_cursor: uuid.UUID | None = None


class MessagePublic(BaseModel):
    id: uuid.UUID
    room_id: uuid.UUID
    community_id: uuid.UUID
    sender_id: uuid.UUID
    seq: int
    client_message_id: uuid.UUID
    content: str
    content_json: dict[str, object]
    reply_to_id: uuid.UUID | None
    edited_at: datetime | None
    deleted_at: datetime | None
    moderation_status: str
    created_at: datetime
    version: int
    attachments: list[MessageAttachmentPublic] = Field(default_factory=list)
    # USER, TIROS_REPLY (Tiro's short reply to an @Tiro message, text in
    # content) or TIROS_SUMMARY: written by Tiros at sender_id's request; show it
    # as a Tiros card from content_json (type "tiros_summary": points,
    # decisions, todos [{text, owner}], open_questions, message_count).
    kind: str = "USER"


class MessagePage(BaseModel):
    items: list[MessagePublic]
    next_before: int | None
    has_more: bool


class GroupTirosCandidate(BaseModel):
    user_id: uuid.UUID
    handle: str
    display_name: str
    matched_tags: list[str]
    avatar_media_id: uuid.UUID | None = None
    headline: str | None = None
    institution: str | None = None


class GroupTirosResult(BaseModel):
    message_id: uuid.UUID
    query: str
    candidates: list[GroupTirosCandidate]
    total: int
    # people (a find-people ask: candidates), summary (@Tiro 总结: a
    # TIROS_SUMMARY message follows) or reply (a TIROS_REPLY message follows)
    mode: Literal["people", "summary", "reply"] = "people"


class GroupReceiptCount(BaseModel):
    message_id: uuid.UUID
    read_count: int
    # members who could read it (active, joined before it was sent, sharing receipts, not blocked)
    total: int


class GroupReceipts(BaseModel):
    """Read counts for your latest messages in a room (empty when your
    发送已读回执 is off)."""

    items: list[GroupReceiptCount]


class ReceiptPerson(BaseModel):
    user_id: uuid.UUID
    name: str
    avatar_media_id: uuid.UUID | None = None


class GroupMessageReaders(BaseModel):
    read_count: int
    total: int
    # large groups: counts only, the lists stay empty
    count_only: bool
    read: list[ReceiptPerson]
    unread: list[ReceiptPerson]


class ReadCursorUpdate(BaseModel):
    last_read_seq: int = Field(ge=0)


class ReadCursorPublic(BaseModel):
    room_id: uuid.UUID
    user_id: uuid.UUID
    last_read_seq: int
    updated_at: datetime


class DirectConversationPublic(BaseModel):
    id: uuid.UUID
    connection_id: uuid.UUID | None
    contact_id: uuid.UUID | None
    status: str
    next_message_seq: int
    created_at: datetime
    updated_at: datetime
    last_read_seq: int = 0
    unread_count: int = 0
    my_pinned: bool = False
    my_mute_mode: Literal["NONE", "IMPORTANT", "SILENT"] = "NONE"
    my_hidden: bool = False
    # The other person, shown the way the viewer may see them (content.service name rule).
    peer_id: uuid.UUID | None = None
    peer_name: str | None = None
    avatar_media_id: uuid.UUID | None = None


class DirectConversationSettingPublic(BaseModel):
    conversation_id: uuid.UUID
    user_id: uuid.UUID
    pinned: bool
    mute_mode: Literal["NONE", "IMPORTANT", "SILENT"]
    hidden: bool
    # 0 until first saved; send it back as If-Match.
    version: int


class DirectConversationSettingUpdate(BaseModel):
    pinned: bool | None = None
    mute_mode: Literal["NONE", "IMPORTANT", "SILENT"] | None = None
    hidden: bool | None = None


class DirectReadCursorPublic(BaseModel):
    conversation_id: uuid.UUID
    user_id: uuid.UUID
    last_read_seq: int
    updated_at: datetime


class ContactPublic(BaseModel):
    id: uuid.UUID
    peer_id: uuid.UUID
    peer_handle: str
    peer_name: str
    # The peer's avatar when the viewer may see their public page, else None.
    avatar_media_id: uuid.UUID | None = None
    status: str
    requester_id: uuid.UUID
    recipient_id: uuid.UUID
    conversation_id: uuid.UUID | None
    version: int
    updated_at: datetime


class ContactRequestCreate(BaseModel):
    handle: str = Field(min_length=3, max_length=32)


class DirectMessageCreate(BaseModel):
    client_message_id: uuid.UUID
    content: str = Field(min_length=1, max_length=10_000)
    # A share card ({"type": "share", kind, id, title, link, ...}), a sticker or a
    # big-emoji marker (app/stickers/messages.py).
    content_json: Annotated[dict[str, object] | None, AfterValidator(validate_direct_json)] = None
    # A message in the same conversation.
    reply_to_id: uuid.UUID | None = None


class DirectReplyPreview(BaseModel):
    id: uuid.UUID
    sender_id: uuid.UUID
    sender_name: str
    # First 60 characters, or 「原消息已撤回」 when it was recalled.
    preview: str
    recalled: bool


class DirectMessagePublic(BaseModel):
    id: uuid.UUID
    conversation_id: uuid.UUID
    sender_id: uuid.UUID
    seq: int
    client_message_id: uuid.UUID
    content: str
    edited_at: datetime | None
    deleted_at: datetime | None
    created_at: datetime
    version: int
    content_json: dict[str, object] | None = None
    attachments: list[MessageAttachmentPublic] = Field(default_factory=list)
    reply_to_id: uuid.UUID | None = None
    reply_to: DirectReplyPreview | None = None
    # Only on your own messages: whether the other person has read it. None
    # when either side has 发送已读回执 off (or the message isn't yours).
    read_by_peer: bool | None = None


class ReportCreate(BaseModel):
    reason_code: Literal[
        "ACADEMIC_FRAUD",
        "HARASSMENT",
        "SCAM",
        "SPAM",
        "ILLEGAL_TRANSACTION",
        "OTHER",
    ]
    details: str | None = Field(default=None, max_length=2000)


class ReportPublic(BaseModel):
    id: uuid.UUID
    community_id: uuid.UUID
    room_id: uuid.UUID
    message_id: uuid.UUID
    reporter_id: uuid.UUID
    reason_code: str
    details: str | None
    status: str
    created_at: datetime


class ModerationActionCreate(BaseModel):
    action_type: Literal["HIDE_MESSAGE", "MUTE", "UNMUTE", "BAN"]
    target_user_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    reason_code: str = Field(min_length=1, max_length=64)
    details: str | None = Field(default=None, max_length=2000)
    expires_at: datetime | None = None


class ModerationActionPublic(BaseModel):
    id: uuid.UUID
    community_id: uuid.UUID
    actor_id: uuid.UUID
    target_user_id: uuid.UUID | None
    message_id: uuid.UUID | None
    action_type: str
    reason_code: str
    details: str | None
    created_at: datetime
