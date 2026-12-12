import hashlib
import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import NoReturn

from sqlalchemy import and_, or_
from sqlmodel import Session, col, func, select

from app.agent.models import Connection, OutboxEvent, UserBlock
from app.community.models import Community, CommunityMembership
from app.community.policy import active_membership_for, can_read_history
from app.messaging.models import (
    CommunityMemberMute,
    CommunityMessage,
    CommunityRoom,
    CommunityRoomEvent,
    ContactRelation,
    DirectConversation,
    DirectConversationSetting,
    DirectMessage,
    DirectReadCursor,
    MessageReadCursor,
    utc_now,
)
from app.messaging.schemas import (
    DirectConversationSettingUpdate,
    DirectMessageCreate,
    MessageCreate,
    RoomCreate,
)
from app.stickers.messages import (
    BIG_EMOJI_MAX,
    big_emoji_count,
    check_sticker_message,
    link_sticker,
)

RECALL_WINDOW = timedelta(minutes=2)


class MessagingError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _fail(code: str, message: str, status_code: int = 400) -> NoReturn:
    raise MessagingError(code, message, status_code)


def _active_room(
    session: Session, *, room_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[CommunityRoom, CommunityMembership]:
    room = session.get(CommunityRoom, room_id)
    if not room or room.status != "ACTIVE":
        _fail("ROOM_NOT_FOUND", "Room not found", 404)
    community = session.get(Community, room.community_id)
    membership = active_membership_for(session, room.community_id, user_id)
    if not community or community.status != "ACTIVE" or not membership:
        _fail("ROOM_NOT_FOUND", "Room not found", 404)
    return room, membership


def room_for_member(session: Session, *, room_id: uuid.UUID, user_id: uuid.UUID) -> CommunityRoom:
    return _active_room(session, room_id=room_id, user_id=user_id)[0]


def _locked_room(session: Session, room_id: uuid.UUID) -> CommunityRoom:
    statement = (
        select(CommunityRoom)
        .where(CommunityRoom.id == room_id)
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    room = session.exec(statement).one()
    return room


def _append_room_event(
    session: Session,
    room: CommunityRoom,
    event_type: str,
    *,
    message_id: uuid.UUID | None,
    payload: dict[str, object],
) -> CommunityRoomEvent:
    room.next_event_seq += 1
    room.updated_at = utc_now()
    room.version += 1
    event = CommunityRoomEvent(
        room_id=room.id,
        community_id=room.community_id,
        seq=room.next_event_seq,
        event_type=event_type,
        message_id=message_id,
        payload=payload,
    )
    session.add(room)
    session.add(event)
    return event


def _message_hash(data: MessageCreate) -> str:
    raw = json.dumps(
        data.model_dump(mode="json"), sort_keys=True, ensure_ascii=False
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def create_room(
    session: Session,
    *,
    community_id: uuid.UUID,
    actor_id: uuid.UUID,
    data: RoomCreate,
) -> CommunityRoom:
    community = session.get(Community, community_id)
    membership = active_membership_for(session, community_id, actor_id)
    if (
        not community
        or community.status != "ACTIVE"
        or not membership
        or membership.role not in {"OWNER", "MODERATOR"}
    ):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    duplicate = session.exec(
        select(CommunityRoom).where(
            CommunityRoom.community_id == community_id,
            CommunityRoom.name == data.name.strip(),
        )
    ).first()
    if duplicate:
        _fail("ROOM_NAME_TAKEN", "Room name is already in use", 409)
    room = CommunityRoom(
        community_id=community_id,
        name=data.name.strip(),
        room_type=data.room_type,
        created_by=actor_id,
    )
    session.add(room)
    session.flush()
    session.add(
        OutboxEvent(
            aggregate_type="community_room",
            aggregate_id=room.id,
            event_type="room.created",
            payload={
                "room_id": str(room.id),
                "community_id": str(community_id),
            },
        )
    )
    session.commit()
    session.refresh(room)
    return room


def list_rooms(
    session: Session, *, community_id: uuid.UUID, user_id: uuid.UUID
) -> list[CommunityRoom]:
    community = session.get(Community, community_id)
    if (
        not community
        or community.status != "ACTIVE"
        or not active_membership_for(session, community_id, user_id)
    ):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    return list(
        session.exec(
            select(CommunityRoom)
            .where(
                CommunityRoom.community_id == community_id,
                CommunityRoom.status == "ACTIVE",
            )
            .order_by(col(CommunityRoom.created_at), col(CommunityRoom.id))
        ).all()
    )


def _is_muted(session: Session, community_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    mute = session.exec(
        select(CommunityMemberMute).where(
            CommunityMemberMute.community_id == community_id,
            CommunityMemberMute.user_id == user_id,
            CommunityMemberMute.status == "ACTIVE",
        )
    ).first()
    if not mute:
        return False
    expires_at = mute.expires_at
    if expires_at:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if expires_at <= datetime.now(UTC):
            mute.status = "EXPIRED"
            mute.updated_at = utc_now()
            session.add(mute)
            return False
    return True


def _check_at_all(
    session: Session, community: Community, membership: CommunityMembership, content: str
) -> None:
    """@所有人 的权限和次数（community/org.py）。"""
    from app.community.org import OrgError, check_at_all

    try:
        check_at_all(session, community, membership, content)
    except OrgError as error:
        _fail(error.code, error.message, error.status_code)


def send_message(
    session: Session,
    *,
    room_id: uuid.UUID,
    actor_id: uuid.UUID,
    data: MessageCreate,
) -> tuple[CommunityMessage, bool]:
    room, membership = _active_room(session, room_id=room_id, user_id=actor_id)
    if room.room_type == "ANNOUNCEMENT" and membership.role not in {
        "OWNER",
        "MODERATOR",
    }:
        _fail("ANNOUNCEMENT_POST_FORBIDDEN", "Only moderators can post here", 403)
    if _is_muted(session, room.community_id, actor_id):
        _fail("MEMBER_MUTED", "Member is muted", 403)
    previous = session.exec(
        select(CommunityMessage).where(
            CommunityMessage.room_id == room_id,
            CommunityMessage.sender_id == actor_id,
            CommunityMessage.client_message_id == data.client_message_id,
        )
    ).first()
    if previous:
        community = session.get(Community, room.community_id)
        if community is None or not can_read_history(community, membership, previous.created_at):
            _fail("MESSAGE_NOT_FOUND", "Message not found", 404)
        if previous.payload_hash != _message_hash(data):
            _fail(
                "IDEMPOTENCY_CONFLICT",
                "client_message_id was already used with another payload",
                409,
            )
        return previous, False
    community = session.get(Community, room.community_id)
    if community is None:
        _fail("ROOM_NOT_FOUND", "Room not found", 404)
    if re.search(r"@tiros?(?![a-z0-9_])", data.content, flags=re.IGNORECASE) and not community.allow_tiros:
        _fail("GROUP_TIROS_DISABLED", "Tiro is disabled in this group", 403)
    if data.reply_to_id:
        reply = session.get(CommunityMessage, data.reply_to_id)
        community = session.get(Community, room.community_id)
        if not reply or reply.room_id != room_id or community is None or not can_read_history(
            community, membership, reply.created_at
        ):
            _fail("REPLY_NOT_FOUND", "Reply target not found", 404)
    sticker_media = check_sticker_message(session, actor_id, data.content, data.content_json, _fail)
    _check_at_all(session, community, membership, data.content)

    room = _locked_room(session, room_id)
    room.next_message_seq += 1
    message = CommunityMessage(
        room_id=room.id,
        community_id=room.community_id,
        sender_id=actor_id,
        seq=room.next_message_seq,
        client_message_id=data.client_message_id,
        payload_hash=_message_hash(data),
        content=data.content,
        content_json=dict(data.content_json),
        reply_to_id=data.reply_to_id,
    )
    session.add(message)
    session.flush()
    link_sticker(session, sticker_media, community_message_id=message.id)
    event = _append_room_event(
        session,
        room,
        "message.created",
        message_id=message.id,
        payload={"message_id": str(message.id), "message_seq": message.seq},
    )
    session.add(
        OutboxEvent(
            aggregate_type="community_message",
            aggregate_id=message.id,
            event_type="message.created",
            payload={
                "room_id": str(room.id),
                "community_id": str(room.community_id),
                "message_id": str(message.id),
                "message_seq": message.seq,
                "event_seq": event.seq,
            },
        )
    )
    session.commit()
    session.refresh(message)
    return message, True


def list_messages(
    session: Session,
    *,
    room_id: uuid.UUID,
    user_id: uuid.UUID,
    before: int | None,
    limit: int,
) -> tuple[list[CommunityMessage], bool]:
    room, membership = _active_room(session, room_id=room_id, user_id=user_id)
    community = session.get(Community, room.community_id)
    assert community is not None
    query = select(CommunityMessage).where(CommunityMessage.room_id == room_id)
    if not community.history_visible_to_new_members:
        query = query.where(col(CommunityMessage.created_at) >= membership.joined_at)
    if before is not None:
        query = query.where(CommunityMessage.seq < before)
    rows = session.exec(
        query.order_by(col(CommunityMessage.seq).desc()).limit(limit + 1)
    ).all()
    has_more = len(rows) > limit
    return list(reversed(rows[:limit])), has_more


def edit_message(
    session: Session,
    *,
    message_id: uuid.UUID,
    actor_id: uuid.UUID,
    content: str,
    expected_version: int,
) -> CommunityMessage:
    message = session.get(CommunityMessage, message_id)
    if not message or message.sender_id != actor_id:
        _fail("MESSAGE_NOT_FOUND", "Message not found", 404)
    room, membership = _active_room(session, room_id=message.room_id, user_id=actor_id)
    community = session.get(Community, room.community_id)
    if community is None or not can_read_history(community, membership, message.created_at):
        _fail("MESSAGE_NOT_FOUND", "Message not found", 404)
    if message.deleted_at or message.moderation_status != "VISIBLE" or message.kind != "USER" or (
        message.content_json.get("type") == "sticker"
    ):
        _fail("MESSAGE_NOT_EDITABLE", "Message cannot be edited", 409)
    if message.version != expected_version:
        _fail("MESSAGE_VERSION_CHANGED", "Message version changed", 409)
    room = _locked_room(session, message.room_id)
    message.content = content
    if message.content_json.get("type") == "big_emoji" and (big_emoji_count(content) or 99) > BIG_EMOJI_MAX:
        message.content_json = {}
    message.edited_at = utc_now()
    message.version += 1
    session.add(message)
    event = _append_room_event(
        session,
        room,
        "message.edited",
        message_id=message.id,
        payload={"message_id": str(message.id), "version": message.version},
    )
    session.add(
        OutboxEvent(
            aggregate_type="community_message",
            aggregate_id=message.id,
            event_type="message.edited",
            payload={"room_id": str(room.id), "event_seq": event.seq},
        )
    )
    session.commit()
    session.refresh(message)
    return message


def delete_message(
    session: Session, *, message_id: uuid.UUID, actor_id: uuid.UUID
) -> CommunityMessage:
    message = session.get(CommunityMessage, message_id)
    if not message or message.sender_id != actor_id:
        _fail("MESSAGE_NOT_FOUND", "Message not found", 404)
    room, membership = _active_room(session, room_id=message.room_id, user_id=actor_id)
    community = session.get(Community, room.community_id)
    if community is None or not can_read_history(community, membership, message.created_at):
        _fail("MESSAGE_NOT_FOUND", "Message not found", 404)
    if message.deleted_at:
        return message
    room = _locked_room(session, message.room_id)
    message.deleted_at = utc_now()
    message.content = ""
    message.content_json = {}
    message.version += 1
    session.add(message)
    event = _append_room_event(
        session,
        room,
        "message.deleted",
        message_id=message.id,
        payload={"message_id": str(message.id), "version": message.version},
    )
    session.add(
        OutboxEvent(
            aggregate_type="community_message",
            aggregate_id=message.id,
            event_type="message.deleted",
            payload={"room_id": str(room.id), "event_seq": event.seq},
        )
    )
    session.commit()
    session.refresh(message)
    return message


def update_read_cursor(
    session: Session,
    *,
    room_id: uuid.UUID,
    user_id: uuid.UUID,
    last_read_seq: int,
) -> MessageReadCursor:
    room, _ = _active_room(session, room_id=room_id, user_id=user_id)
    if last_read_seq > room.next_message_seq:
        _fail("READ_CURSOR_INVALID", "Read cursor exceeds room sequence", 409)
    cursor = session.exec(
        select(MessageReadCursor).where(
            MessageReadCursor.room_id == room_id,
            MessageReadCursor.user_id == user_id,
        )
    ).first()
    if not cursor:
        cursor = MessageReadCursor(room_id=room_id, user_id=user_id)
    cursor.last_read_seq = max(cursor.last_read_seq, last_read_seq)
    cursor.updated_at = utc_now()
    session.add(cursor)
    session.commit()
    session.refresh(cursor)
    return cursor


def get_read_cursor(
    session: Session, *, room_id: uuid.UUID, user_id: uuid.UUID,
) -> MessageReadCursor:
    _active_room(session, room_id=room_id, user_id=user_id)
    cursor = session.exec(select(MessageReadCursor).where(
        MessageReadCursor.room_id == room_id,
        MessageReadCursor.user_id == user_id,
    )).first()
    return cursor or MessageReadCursor(room_id=room_id, user_id=user_id)


def community_last_seq(session: Session, community_id: uuid.UUID) -> int:
    """Highest message seq in the community's active rooms (deleted ones included: any change bumps it)."""
    return int(session.exec(
        select(func.coalesce(func.max(CommunityMessage.seq), 0))
        .join(CommunityRoom, col(CommunityMessage.room_id) == col(CommunityRoom.id))
        .where(CommunityMessage.community_id == community_id, CommunityRoom.status == "ACTIVE")
    ).one())


def community_unread_count(
    session: Session, *, community: Community, user_id: uuid.UUID,
) -> int:
    membership = active_membership_for(session, community.id, user_id)
    if membership is None:
        return 0
    hidden = set(session.exec(select(UserBlock.blocked_id).where(
        UserBlock.blocker_id == user_id,
    )).all()) | set(session.exec(select(UserBlock.blocker_id).where(
        UserBlock.blocked_id == user_id,
    )).all())
    statement = (select(func.count()).select_from(CommunityMessage)
        .join(CommunityRoom, col(CommunityMessage.room_id) == col(CommunityRoom.id))
        .outerjoin(MessageReadCursor, and_(
            col(MessageReadCursor.room_id) == col(CommunityMessage.room_id),
            col(MessageReadCursor.user_id) == user_id,
        ))
        .where(
            CommunityMessage.community_id == community.id,
            CommunityRoom.status == "ACTIVE",
            CommunityMessage.sender_id != user_id,
            col(CommunityMessage.sender_id).not_in(hidden),
            col(CommunityMessage.deleted_at).is_(None),
            CommunityMessage.moderation_status == "VISIBLE",
            col(CommunityMessage.seq) > func.coalesce(MessageReadCursor.last_read_seq, 0),
        ))
    if not community.history_visible_to_new_members:
        statement = statement.where(col(CommunityMessage.created_at) >= membership.joined_at)
    return int(session.exec(statement).one())


def community_last_seqs(session: Session, community_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """community_last_seq for many communities in one query (missing = 0)."""
    if not community_ids:
        return {}
    rows = session.exec(
        select(CommunityMessage.community_id, func.max(CommunityMessage.seq))
        .join(CommunityRoom, col(CommunityMessage.room_id) == col(CommunityRoom.id))
        .where(col(CommunityMessage.community_id).in_(community_ids), CommunityRoom.status == "ACTIVE")
        .group_by(col(CommunityMessage.community_id))
    ).all()
    return {community_id: int(seq or 0) for community_id, seq in rows}


def community_unread_counts(
    session: Session, *, community_ids: list[uuid.UUID], user_id: uuid.UUID,
) -> dict[uuid.UUID, int]:
    """community_unread_count for many communities with a fixed number of
    queries (two for blocks, one grouped count); missing = 0. Communities
    where the user has no active membership count 0, as there."""
    if not community_ids:
        return {}
    hidden = set(session.exec(select(UserBlock.blocked_id).where(
        UserBlock.blocker_id == user_id,
    )).all()) | set(session.exec(select(UserBlock.blocker_id).where(
        UserBlock.blocked_id == user_id,
    )).all())
    statement = (select(CommunityMessage.community_id, func.count())
        .join(CommunityRoom, col(CommunityMessage.room_id) == col(CommunityRoom.id))
        .join(Community, col(Community.id) == col(CommunityMessage.community_id))
        .join(CommunityMembership, and_(
            col(CommunityMembership.community_id) == col(CommunityMessage.community_id),
            col(CommunityMembership.user_id) == user_id,
            col(CommunityMembership.status) == "ACTIVE",
        ))
        .outerjoin(MessageReadCursor, and_(
            col(MessageReadCursor.room_id) == col(CommunityMessage.room_id),
            col(MessageReadCursor.user_id) == user_id,
        ))
        .where(
            col(CommunityMessage.community_id).in_(community_ids),
            CommunityRoom.status == "ACTIVE",
            CommunityMessage.sender_id != user_id,
            col(CommunityMessage.sender_id).not_in(hidden),
            col(CommunityMessage.deleted_at).is_(None),
            CommunityMessage.moderation_status == "VISIBLE",
            col(CommunityMessage.seq) > func.coalesce(MessageReadCursor.last_read_seq, 0),
            or_(col(Community.history_visible_to_new_members),
                col(CommunityMessage.created_at) >= col(CommunityMembership.joined_at)),
        )
        .group_by(col(CommunityMessage.community_id)))
    return {community_id: int(count) for community_id, count in session.exec(statement).all()}


def list_events(
    session: Session,
    *,
    room_id: uuid.UUID,
    user_id: uuid.UUID,
    after_seq: int,
) -> list[CommunityRoomEvent]:
    room, membership = _active_room(session, room_id=room_id, user_id=user_id)
    community = session.get(Community, room.community_id)
    assert community is not None
    statement = select(CommunityRoomEvent).where(
        CommunityRoomEvent.room_id == room_id,
        CommunityRoomEvent.seq > after_seq,
    )
    if not community.history_visible_to_new_members:
        statement = statement.outerjoin(CommunityMessage,
            col(CommunityRoomEvent.message_id) == col(CommunityMessage.id)).where(
            col(CommunityRoomEvent.created_at) >= membership.joined_at,
            or_(col(CommunityRoomEvent.message_id).is_(None),
                col(CommunityMessage.created_at) >= membership.joined_at),
        )
    return list(
        session.exec(
            statement.order_by(col(CommunityRoomEvent.seq))
        ).all()
    )


def ensure_direct_conversation(
    session: Session, connection: Connection
) -> DirectConversation:
    if connection.status != "ACCEPTED":
        _fail("CONNECTION_NOT_ACCEPTED", "Connection is not accepted", 409)
    conversation = session.exec(
        select(DirectConversation).where(
            DirectConversation.connection_id == connection.id
        )
    ).first()
    if conversation:
        return conversation
    conversation = DirectConversation(connection_id=connection.id)
    session.add(conversation)
    session.flush()
    session.add(
        OutboxEvent(
            aggregate_type="direct_conversation",
            aggregate_id=conversation.id,
            event_type="conversation.created",
            payload={
                "conversation_id": str(conversation.id),
                "connection_id": str(connection.id),
            },
        )
    )
    return conversation


def _conversation_for_participant(
    session: Session, conversation_id: uuid.UUID, user_id: uuid.UUID
) -> DirectConversation:
    conversation = session.get(DirectConversation, conversation_id)
    if conversation is None or conversation.status != "ACTIVE":
        _fail("CONVERSATION_NOT_FOUND", "Conversation not found", 404)
    if conversation.connection_id:
        connection = session.get(Connection, conversation.connection_id)
        valid = connection is not None and connection.status == "ACCEPTED" and user_id in {
            connection.requester_id, connection.recipient_id,
        }
        peers = (connection.requester_id, connection.recipient_id) if connection else None
    else:
        contact = session.get(ContactRelation, conversation.contact_id) if conversation.contact_id else None
        valid = contact is not None and contact.status == "ACCEPTED" and user_id in {
            contact.requester_id, contact.recipient_id,
        }
        peers = (contact.requester_id, contact.recipient_id) if contact else None
    if not valid or peers is None or session.exec(select(UserBlock.id).where(
        ((UserBlock.blocker_id == peers[0]) & (UserBlock.blocked_id == peers[1]))
        | ((UserBlock.blocker_id == peers[1]) & (UserBlock.blocked_id == peers[0]))
    )).first() is not None:
        _fail("CONVERSATION_NOT_FOUND", "Conversation not found", 404)
    return conversation


def list_direct_conversations(
    session: Session, *, user_id: uuid.UUID
) -> list[DirectConversation]:
    rows = session.exec(
        select(DirectConversation)
        .outerjoin(Connection, col(DirectConversation.connection_id) == Connection.id)
        .outerjoin(ContactRelation, col(DirectConversation.contact_id) == ContactRelation.id)
        .where(
            DirectConversation.status == "ACTIVE",
            or_(
                (col(Connection.status) == "ACCEPTED") &
                ((col(Connection.requester_id) == user_id) | (col(Connection.recipient_id) == user_id)),
                (col(ContactRelation.status) == "ACCEPTED") &
                ((col(ContactRelation.requester_id) == user_id) | (col(ContactRelation.recipient_id) == user_id)),
            ),
        )
        .order_by(col(DirectConversation.updated_at).desc())
    ).all()
    visible: list[DirectConversation] = []
    for conversation in rows:
        try:
            _conversation_for_participant(session, conversation.id, user_id)
        except MessagingError:
            continue
        visible.append(conversation)
    return visible


def direct_unread_counts(
    session: Session, *, user_id: uuid.UUID, conversation_ids: list[uuid.UUID],
) -> dict[uuid.UUID, int]:
    if not conversation_ids:
        return {}
    rows = session.exec(
        select(DirectMessage.conversation_id, func.count())
        .outerjoin(DirectReadCursor, and_(
            col(DirectReadCursor.conversation_id) == col(DirectMessage.conversation_id),
            col(DirectReadCursor.user_id) == user_id,
        ))
        .where(
            col(DirectMessage.conversation_id).in_(conversation_ids),
            DirectMessage.sender_id != user_id,
            col(DirectMessage.deleted_at).is_(None),
            col(DirectMessage.seq) > func.coalesce(DirectReadCursor.last_read_seq, 0),
        )
        .group_by(col(DirectMessage.conversation_id))
    ).all()
    return dict(rows)


def get_direct_read_cursor(
    session: Session, *, conversation_id: uuid.UUID, user_id: uuid.UUID,
) -> DirectReadCursor:
    _conversation_for_participant(session, conversation_id, user_id)
    cursor = session.exec(select(DirectReadCursor).where(
        DirectReadCursor.conversation_id == conversation_id,
        DirectReadCursor.user_id == user_id,
    )).first()
    return cursor or DirectReadCursor(conversation_id=conversation_id, user_id=user_id)


def update_direct_read_cursor(
    session: Session, *, conversation_id: uuid.UUID, user_id: uuid.UUID,
    last_read_seq: int,
) -> DirectReadCursor:
    conversation = _conversation_for_participant(session, conversation_id, user_id)
    statement = select(DirectConversation).where(DirectConversation.id == conversation.id)
    if session.get_bind().dialect.name != "sqlite":
        session.exec(statement.with_for_update()).one()
    if last_read_seq > conversation.next_message_seq:
        _fail("READ_CURSOR_INVALID", "Read cursor exceeds conversation sequence", 409)
    cursor = get_direct_read_cursor(session, conversation_id=conversation_id, user_id=user_id)
    cursor.last_read_seq = max(cursor.last_read_seq, last_read_seq)
    cursor.updated_at = utc_now()
    session.add(cursor)
    session.commit()
    session.refresh(cursor)
    return cursor


def list_direct_messages(
    session: Session,
    *,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    before: int | None,
    limit: int,
) -> list[DirectMessage]:
    _conversation_for_participant(session, conversation_id, user_id)
    query = select(DirectMessage).where(
        DirectMessage.conversation_id == conversation_id
    )
    if before is not None:
        query = query.where(DirectMessage.seq < before)
    rows = session.exec(
        query.order_by(col(DirectMessage.seq).desc()).limit(limit)
    ).all()
    return list(reversed(rows))


def send_direct_message(
    session: Session,
    *,
    conversation_id: uuid.UUID,
    actor_id: uuid.UUID,
    data: DirectMessageCreate,
) -> tuple[DirectMessage, bool]:
    _conversation_for_participant(session, conversation_id, actor_id)
    # exclude_none keeps hashes of messages sent before reply_to_id existed.
    payload_hash = hashlib.sha256(
        json.dumps(data.model_dump(mode="json", exclude_none=True), sort_keys=True).encode()
    ).hexdigest()
    previous = session.exec(
        select(DirectMessage).where(
            DirectMessage.conversation_id == conversation_id,
            DirectMessage.sender_id == actor_id,
            DirectMessage.client_message_id == data.client_message_id,
        )
    ).first()
    if previous:
        if previous.payload_hash != payload_hash:
            _fail(
                "IDEMPOTENCY_CONFLICT",
                "client_message_id was already used with another payload",
                409,
            )
        return previous, False
    if data.reply_to_id is not None:
        original = session.get(DirectMessage, data.reply_to_id)
        if original is None or original.conversation_id != conversation_id:
            _fail("REPLY_NOT_FOUND", "Reply target not found", 404)
    sticker_media = check_sticker_message(session, actor_id, data.content, data.content_json, _fail)
    statement = (
        select(DirectConversation)
        .where(DirectConversation.id == conversation_id)
        .execution_options(populate_existing=True)
    )
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    conversation = session.exec(statement).one()
    conversation.next_message_seq += 1
    conversation.updated_at = utc_now()
    message = DirectMessage(
        conversation_id=conversation.id,
        sender_id=actor_id,
        seq=conversation.next_message_seq,
        client_message_id=data.client_message_id,
        payload_hash=payload_hash,
        content=data.content,
        content_json=data.content_json,
        reply_to_id=data.reply_to_id,
    )
    session.add(conversation)
    session.add(message)
    session.flush()
    link_sticker(session, sticker_media, direct_message_id=message.id)
    session.add(
        OutboxEvent(
            aggregate_type="direct_message",
            aggregate_id=message.id,
            event_type="direct_message.created",
            payload={
                "conversation_id": str(conversation.id),
                "message_id": str(message.id),
                "message_seq": message.seq,
            },
        )
    )
    session.commit()
    session.refresh(message)
    return message, True


def recall_direct_message(
    session: Session, *, conversation_id: uuid.UUID, message_id: uuid.UUID,
    actor_id: uuid.UUID,
) -> DirectMessage:
    """Recall your own message within RECALL_WINDOW (2 minutes). Like a group
    message delete: content and attachments go, the row stays as recalled."""
    _conversation_for_participant(session, conversation_id, actor_id)
    message = session.get(DirectMessage, message_id)
    if (message is None or message.conversation_id != conversation_id
            or message.sender_id != actor_id):
        _fail("MESSAGE_NOT_FOUND", "Message not found", 404)
    if message.deleted_at:
        return message
    sent_at = message.created_at if message.created_at.tzinfo else message.created_at.replace(tzinfo=UTC)
    if utc_now() - sent_at > RECALL_WINDOW:
        _fail("MESSAGE_RECALL_EXPIRED", "超过 2 分钟的消息不能撤回", 409)
    message.deleted_at = utc_now()
    message.content = ""
    message.content_json = None
    message.version += 1
    session.add(message)
    session.add(
        OutboxEvent(
            aggregate_type="direct_message",
            aggregate_id=message.id,
            event_type="direct_message.deleted",
            payload={
                "conversation_id": str(conversation_id),
                "message_id": str(message.id),
                "version": message.version,
            },
        )
    )
    session.commit()
    session.refresh(message)
    return message


def get_direct_setting(
    session: Session, *, conversation_id: uuid.UUID, user_id: uuid.UUID,
) -> DirectConversationSetting | None:
    _conversation_for_participant(session, conversation_id, user_id)
    return session.exec(select(DirectConversationSetting).where(
        DirectConversationSetting.conversation_id == conversation_id,
        DirectConversationSetting.user_id == user_id,
    )).first()


def update_direct_setting(
    session: Session, *, conversation_id: uuid.UUID, user_id: uuid.UUID,
    version: int, data: DirectConversationSettingUpdate,
) -> DirectConversationSetting:
    """Same rules as a group's settings/me: If-Match version (0 before the
    first save), only the fields sent change, null is refused."""
    _conversation_for_participant(session, conversation_id, user_id)
    statement = select(DirectConversationSetting).where(
        DirectConversationSetting.conversation_id == conversation_id,
        DirectConversationSetting.user_id == user_id,
    )
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update().execution_options(populate_existing=True)
    setting = session.exec(statement).first()
    if version != (setting.version if setting else 0):
        _fail("VERSION_CONFLICT", "Setting version changed", 412)
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        _fail("SETTING_EMPTY", "No settings to change")
    if setting is None:
        setting = DirectConversationSetting(conversation_id=conversation_id, user_id=user_id)
    for field in ("pinned", "mute_mode", "hidden"):
        if field in changes:
            if changes[field] is None:
                _fail("SETTING_INVALID", "Setting cannot be null")
            setattr(setting, field, changes[field])
    if version > 0:
        setting.version += 1
    setting.updated_at = utc_now()
    session.add(setting)
    session.commit()
    session.refresh(setting)
    return setting
