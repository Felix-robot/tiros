import logging
import uuid
from typing import Literal, NoReturn, cast

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Header,
    HTTPException,
    Query,
    Response,
    status,
)
from fastapi.responses import StreamingResponse
from sqlmodel import Session, col, select

from app.agent.models import Connection
from app.api.deps import CurrentUser, SessionDep
from app.api.sse import Batch, Frame, event_stream_response, idle_cycles
from app.community.moderation import (
    ModerationError,
    apply_moderation_action,
    create_report,
)
from app.content.media import MediaObject, MessageAttachment
from app.content.service import name_of, names_for, visible_public_profiles
from app.core.ai_label import AI_GENERATED
from app.core.config import settings
from app.core.db import engine
from app.core.ratelimit import rate_limit
from app.messaging.models import (
    CommunityMessage,
    ContactRelation,
    DirectConversation,
    DirectConversationSetting,
    DirectMessage,
    DirectReadCursor,
)
from app.messaging.receipts import (
    dm_peer_read_seq,
    group_message_readers,
    group_read_counts,
)
from app.messaging.schemas import (
    DirectConversationPublic,
    DirectConversationSettingPublic,
    DirectConversationSettingUpdate,
    DirectMessageCreate,
    DirectMessagePublic,
    DirectReadCursorPublic,
    DirectReplyPreview,
    GroupMessageReaders,
    GroupReceiptCount,
    GroupReceipts,
    GroupTirosResult,
    MessageAttachmentPublic,
    MessageCreate,
    MessagePage,
    MessagePublic,
    MessageUpdate,
    ModerationActionCreate,
    ModerationActionPublic,
    ReadCursorPublic,
    ReadCursorUpdate,
    ReceiptPerson,
    ReportCreate,
    ReportPublic,
    RoomCreate,
    RoomPublic,
)
from app.messaging.service import (
    MessagingError,
    create_room,
    delete_message,
    direct_unread_counts,
    edit_message,
    get_direct_read_cursor,
    get_direct_setting,
    get_read_cursor,
    list_direct_conversations,
    list_direct_messages,
    list_events,
    list_messages,
    list_rooms,
    recall_direct_message,
    room_for_member,
    send_direct_message,
    send_message,
    update_direct_read_cursor,
    update_direct_setting,
    update_read_cursor,
)
from app.messaging.share import message_display_text
from app.messaging.summary import (
    generate_room_summary,
    is_summary_request,
    summary_status,
)
from app.messaging.tiro_reply import generate_tiro_reply, reply_status, tiro_ask
from app.messaging.tiros import search_group_tiros
from app.models import User

router = APIRouter(tags=["messaging"])
logger = logging.getLogger(__name__)


def fail(error: MessagingError | ModerationError) -> NoReturn:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    )


def message_attachments(session: Session, message_id: uuid.UUID, *, direct: bool = False) -> list[MessageAttachmentPublic]:
    target = MessageAttachment.direct_message_id if direct else MessageAttachment.community_message_id
    bindings = session.exec(select(MessageAttachment).where(target == message_id)
                            .order_by(col(MessageAttachment.position))).all()
    result: list[MessageAttachmentPublic] = []
    for binding in bindings:
        media = session.get(MediaObject, binding.media_id)
        if media is not None and media.status == "READY":
            result.append(MessageAttachmentPublic(id=media.id, filename=media.filename,
                          mime_type=media.mime_type, size_bytes=media.size_bytes))
    return result


def message_public(session: Session, message: CommunityMessage) -> MessagePublic:
    values = message.model_dump()
    if message.deleted_at or message.moderation_status != "VISIBLE":
        values["content"] = ""
        values["content_json"] = {}
        values["attachments"] = []
    else:
        values["attachments"] = message_attachments(session, message.id)
    return MessagePublic.model_validate(values)


RECALLED_TEXT = "原消息已撤回"


def reply_preview(session: Session, viewer_id: uuid.UUID, reply_to_id: uuid.UUID) -> DirectReplyPreview | None:
    original = session.get(DirectMessage, reply_to_id)
    if original is None:
        return None
    page = visible_public_profiles(session, viewer_id, [original.sender_id]).get(original.sender_id)
    sender = session.get(User, original.sender_id)
    return DirectReplyPreview(
        id=original.id, sender_id=original.sender_id,
        sender_name=name_of(original.sender_id, page, sender),
        preview=RECALLED_TEXT if original.deleted_at
        else message_display_text(original.content, original.content_json)[:60],
        recalled=original.deleted_at is not None,
    )


def direct_message_public(
    session: Session, message: DirectMessage, viewer_id: uuid.UUID | None = None,
    peer_read_seq: int | None = None,
) -> DirectMessagePublic:
    values = message.model_dump()
    if peer_read_seq is not None and message.sender_id == viewer_id and not message.deleted_at:
        values["read_by_peer"] = peer_read_seq >= message.seq
    values["attachments"] = [] if message.deleted_at else message_attachments(session, message.id, direct=True)
    if message.reply_to_id is not None and not message.deleted_at:
        values["reply_to"] = reply_preview(session, viewer_id or message.sender_id, message.reply_to_id)
    return DirectMessagePublic.model_validate(values)


@router.get("/conversations", response_model=list[DirectConversationPublic])
def get_conversations(
    session: SessionDep, current_user: CurrentUser
) -> list[DirectConversationPublic]:
    conversations = list_direct_conversations(session, user_id=current_user.id)
    counts = direct_unread_counts(session, user_id=current_user.id,
                                  conversation_ids=[item.id for item in conversations])
    cursors = {item.conversation_id: item.last_read_seq for item in session.exec(
        select(DirectReadCursor).where(
            DirectReadCursor.user_id == current_user.id,
            col(DirectReadCursor.conversation_id).in_([item.id for item in conversations]),
        )
    ).all()}
    settings_by_id = {item.conversation_id: item for item in session.exec(
        select(DirectConversationSetting).where(
            DirectConversationSetting.user_id == current_user.id,
            col(DirectConversationSetting.conversation_id).in_([item.id for item in conversations]),
        )
    ).all()}
    peers = _conversation_peers(session, current_user.id, conversations)
    names = names_for(session, current_user.id, set(peers.values()))
    result = []
    for item in conversations:
        mine = settings_by_id.get(item.id)
        peer_id = peers.get(item.id)
        peer_name, page = names.get(peer_id, (None, None)) if peer_id else (None, None)
        result.append(DirectConversationPublic(
            **item.model_dump(), last_read_seq=cursors.get(item.id, 0),
            unread_count=counts.get(item.id, 0),
            my_pinned=mine.pinned if mine else False,
            my_mute_mode=cast(Literal["NONE", "IMPORTANT", "SILENT"], mine.mute_mode if mine else "NONE"),
            my_hidden=mine.hidden if mine else False,
            peer_id=peer_id, peer_name=peer_name,
            avatar_media_id=page.avatar_media_id if page else None,
        ))
    return result


def _conversation_peers(
    session: Session, viewer_id: uuid.UUID, conversations: list[DirectConversation]
) -> dict[uuid.UUID, uuid.UUID]:
    """conversation id → the other person, in two queries for the whole list."""

    by_connection = {item.connection_id: item.id for item in conversations if item.connection_id}
    by_contact = {item.contact_id: item.id for item in conversations if item.contact_id}
    peers: dict[uuid.UUID, uuid.UUID] = {}
    if by_connection:
        for row in session.exec(select(Connection).where(col(Connection.id).in_(list(by_connection)))).all():
            peers[by_connection[row.id]] = row.recipient_id if row.requester_id == viewer_id else row.requester_id
    if by_contact:
        for rel in session.exec(select(ContactRelation).where(col(ContactRelation.id).in_(list(by_contact)))).all():
            peers[by_contact[rel.id]] = rel.recipient_id if rel.requester_id == viewer_id else rel.requester_id
    return peers


@router.get("/conversations/{conversation_id}/settings/me", response_model=DirectConversationSettingPublic)
def get_my_conversation_setting(
    conversation_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> DirectConversationSettingPublic:
    try:
        setting = get_direct_setting(session, conversation_id=conversation_id, user_id=current_user.id)
    except MessagingError as error:
        fail(error)
    if setting is None:
        return DirectConversationSettingPublic(conversation_id=conversation_id, user_id=current_user.id,
                                               pinned=False, mute_mode="NONE", hidden=False, version=0)
    return DirectConversationSettingPublic.model_validate(setting.model_dump())


@router.patch("/conversations/{conversation_id}/settings/me", response_model=DirectConversationSettingPublic)
def patch_my_conversation_setting(
    conversation_id: uuid.UUID, payload: DirectConversationSettingUpdate,
    session: SessionDep, current_user: CurrentUser,
    if_match: str | None = Header(default=None),
) -> DirectConversationSettingPublic:
    """If-Match: the version from GET (0 before the first save)."""
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"})
    try:
        version = int(if_match.strip().removeprefix("W/").strip('"'))
    except ValueError:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ETAG", "message": "If-Match must be a version"})
    try:
        setting = update_direct_setting(session, conversation_id=conversation_id, user_id=current_user.id,
                                        version=version, data=payload)
    except MessagingError as error:
        fail(error)
    return DirectConversationSettingPublic.model_validate(setting.model_dump())


@router.delete("/conversations/{conversation_id}/messages/{message_id}", response_model=DirectMessagePublic)
def recall_conversation_message(
    conversation_id: uuid.UUID, message_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> DirectMessagePublic:
    """Recall your own message within 2 minutes (409 MESSAGE_RECALL_EXPIRED
    after that). The message stays in the list with deleted_at set and empty
    content."""
    try:
        message = recall_direct_message(session, conversation_id=conversation_id,
                                        message_id=message_id, actor_id=current_user.id)
    except MessagingError as error:
        fail(error)
    return direct_message_public(session, message, current_user.id)


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=list[DirectMessagePublic],
)
def get_direct_messages(
    conversation_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
) -> list[DirectMessagePublic]:
    try:
        messages = list_direct_messages(
            session,
            conversation_id=conversation_id,
            user_id=current_user.id,
            before=before,
            limit=limit,
        )
    except MessagingError as error:
        fail(error)
    peer_seq = _peer_read_seq(session, conversation_id, current_user.id)
    return [direct_message_public(session, item, current_user.id, peer_seq) for item in messages]


def _peer_read_seq(session: Session, conversation_id: uuid.UUID, viewer_id: uuid.UUID) -> int | None:
    conversation = session.get(DirectConversation, conversation_id)
    if conversation is None:
        return None
    peer = _conversation_peers(session, viewer_id, [conversation]).get(conversation.id)
    return dm_peer_read_seq(session, conversation_id=conversation_id, viewer_id=viewer_id, peer_id=peer)


@router.get("/conversations/{conversation_id}/read-cursor", response_model=DirectReadCursorPublic)
def get_conversation_read_cursor(
    conversation_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> DirectReadCursorPublic:
    try:
        cursor = get_direct_read_cursor(session, conversation_id=conversation_id,
                                        user_id=current_user.id)
    except MessagingError as error:
        fail(error)
    return DirectReadCursorPublic(**cursor.model_dump())


@router.post("/conversations/{conversation_id}/read-cursor", response_model=DirectReadCursorPublic)
def post_conversation_read_cursor(
    conversation_id: uuid.UUID, payload: ReadCursorUpdate,
    session: SessionDep, current_user: CurrentUser,
) -> DirectReadCursorPublic:
    try:
        cursor = update_direct_read_cursor(session, conversation_id=conversation_id,
                                           user_id=current_user.id,
                                           last_read_seq=payload.last_read_seq)
    except MessagingError as error:
        fail(error)
    return DirectReadCursorPublic(**cursor.model_dump())


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=DirectMessagePublic,
    status_code=status.HTTP_201_CREATED,
)
def post_direct_message(
    conversation_id: uuid.UUID,
    payload: DirectMessageCreate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> DirectMessagePublic:
    rate_limit("messages", current_user.id, settings.RATE_LIMIT_MESSAGES_PER_USER)
    try:
        message, created = send_direct_message(
            session,
            conversation_id=conversation_id,
            actor_id=current_user.id,
            data=payload,
        )
    except MessagingError as error:
        fail(error)
    response.status_code = 201 if created else 200
    return direct_message_public(session, message, current_user.id,
                                 _peer_read_seq(session, conversation_id, current_user.id))


@router.get("/communities/{community_id}/rooms", response_model=list[RoomPublic])
def get_rooms(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> list[RoomPublic]:
    try:
        rooms = list_rooms(session, community_id=community_id, user_id=current_user.id)
    except MessagingError as error:
        fail(error)
    return [RoomPublic(**room.model_dump()) for room in rooms]


@router.post(
    "/communities/{community_id}/rooms",
    response_model=RoomPublic,
    status_code=status.HTTP_201_CREATED,
)
def post_room(
    community_id: uuid.UUID,
    payload: RoomCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> RoomPublic:
    try:
        room = create_room(
            session,
            community_id=community_id,
            actor_id=current_user.id,
            data=payload,
        )
    except MessagingError as error:
        fail(error)
    return RoomPublic(**room.model_dump())


@router.get("/rooms/{room_id}/messages", response_model=MessagePage)
def get_messages(
    room_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    before: int | None = Query(default=None, ge=1),
    limit: int = Query(default=50, ge=1, le=100),
) -> MessagePage:
    try:
        messages, has_more = list_messages(
            session,
            room_id=room_id,
            user_id=current_user.id,
            before=before,
            limit=limit,
        )
    except MessagingError as error:
        fail(error)
    return MessagePage(
        items=[message_public(session, message) for message in messages],
        next_before=messages[0].seq if has_more and messages else None,
        has_more=has_more,
    )


@router.get(
    "/rooms/{room_id}/messages/{message_id}/tiros",
    response_model=GroupTirosResult,
    dependencies=AI_GENERATED,
)
def get_group_tiros_result(
    room_id: uuid.UUID, message_id: uuid.UUID,
    session: SessionDep, current_user: CurrentUser,
) -> GroupTirosResult:
    try:
        return search_group_tiros(session, room_id=room_id,
                                  message_id=message_id, viewer_id=current_user.id)
    except MessagingError as error:
        fail(error)


@router.post(
    "/rooms/{room_id}/messages",
    response_model=MessagePublic,
    status_code=status.HTTP_201_CREATED,
)
def post_message(
    room_id: uuid.UUID,
    payload: MessageCreate,
    response: Response,
    background: BackgroundTasks,
    session: SessionDep,
    current_user: CurrentUser,
) -> MessagePublic:
    """A message with @Tiros and 总结/整理/归纳/纪要 also asks Tiros to summarise
    the room. Header X-Tiros-Summary: queued (the summary arrives as a new
    TIROS_SUMMARY message), rate_limited (one per room per 2 minutes) or
    quota_exceeded. Any other @Tiro message without a find-people ask gets a
    short reply: header X-Tiros-Reply (same states; a TIROS_REPLY message)."""
    rate_limit("messages", current_user.id, settings.RATE_LIMIT_MESSAGES_PER_USER)
    try:
        message, created = send_message(
            session, room_id=room_id, actor_id=current_user.id, data=payload
        )
    except MessagingError as error:
        fail(error)
    response.status_code = 201 if created else 200
    response.headers["ETag"] = f'"{message.version}"'
    if created and is_summary_request(message.content):
        state = summary_status(session, room_id=room_id, user_id=current_user.id)
        response.headers["X-Tiros-Summary"] = state
        if state == "queued":
            background.add_task(run_room_summary, message.id, current_user.id)
    elif created and tiro_ask(message.content) == "reply":
        # Not a summary or a find-people ask: Tiro answers briefly (X-Tiros-Reply,
        # same states as X-Tiros-Summary; the answer arrives as a TIROS_REPLY message).
        state = reply_status(session, room_id=room_id, user_id=current_user.id)
        response.headers["X-Tiros-Reply"] = state
        if state == "queued":
            background.add_task(run_tiro_reply, message.id, current_user.id)
    return message_public(session, message)


def run_tiro_reply(request_message_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """After the response, like run_room_summary."""
    try:
        with Session(engine) as reply_session:
            generate_tiro_reply(
                reply_session, request_message_id=request_message_id, user_id=user_id
            )
    except Exception:
        logger.exception("Tiro group reply failed for message %s", request_message_id)


def run_room_summary(request_message_id: uuid.UUID, user_id: uuid.UUID) -> None:
    """After the response: the model call must not hold up sending."""
    try:
        with Session(engine) as summary_session:
            generate_room_summary(
                summary_session, request_message_id=request_message_id, user_id=user_id
            )
    except Exception:
        logger.exception("Tiros room summary failed for message %s", request_message_id)


@router.patch("/messages/{message_id}", response_model=MessagePublic)
def patch_message(
    message_id: uuid.UUID,
    payload: MessageUpdate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> MessagePublic:
    try:
        message = edit_message(
            session,
            message_id=message_id,
            actor_id=current_user.id,
            content=payload.content,
            expected_version=payload.expected_version,
        )
    except MessagingError as error:
        fail(error)
    response.headers["ETag"] = f'"{message.version}"'
    return message_public(session, message)


@router.delete("/messages/{message_id}", response_model=MessagePublic)
def remove_message(
    message_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> MessagePublic:
    try:
        return message_public(session,
            delete_message(session, message_id=message_id, actor_id=current_user.id)
        )
    except MessagingError as error:
        fail(error)


@router.post("/rooms/{room_id}/read-cursor", response_model=ReadCursorPublic)
def post_read_cursor(
    room_id: uuid.UUID,
    payload: ReadCursorUpdate,
    session: SessionDep,
    current_user: CurrentUser,
) -> ReadCursorPublic:
    try:
        cursor = update_read_cursor(
            session,
            room_id=room_id,
            user_id=current_user.id,
            last_read_seq=payload.last_read_seq,
        )
    except MessagingError as error:
        fail(error)
    return ReadCursorPublic(**cursor.model_dump())


@router.get("/rooms/{room_id}/read-cursor", response_model=ReadCursorPublic)
def read_cursor(
    room_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> ReadCursorPublic:
    try:
        cursor = get_read_cursor(session, room_id=room_id, user_id=current_user.id)
    except MessagingError as error:
        fail(error)
    return ReadCursorPublic(**cursor.model_dump())


@router.get("/rooms/{room_id}/receipts", response_model=GroupReceipts)
def get_room_receipts(
    room_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> GroupReceipts:
    """「n 人已读」 for your latest messages; the chat polls this while it is on screen."""
    try:
        room = room_for_member(session, room_id=room_id, user_id=current_user.id)
    except MessagingError as error:
        fail(error)
    counts = group_read_counts(session, room=room, viewer_id=current_user.id)
    return GroupReceipts(items=[
        GroupReceiptCount(message_id=mid, read_count=n, total=total)
        for mid, (n, total) in counts.items()
    ])


@router.get("/rooms/{room_id}/messages/{message_id}/receipts", response_model=GroupMessageReaders)
def get_message_readers(
    room_id: uuid.UUID, message_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> GroupMessageReaders:
    """Who has read one of your messages (and who hasn't yet)."""
    try:
        room_for_member(session, room_id=room_id, user_id=current_user.id)
    except MessagingError as error:
        fail(error)
    message = session.get(CommunityMessage, message_id)
    if message is None or message.room_id != room_id or message.sender_id != current_user.id \
            or message.deleted_at is not None:
        fail(MessagingError("MESSAGE_NOT_FOUND", "消息不存在", 404))
    result = group_message_readers(session, message=message, viewer_id=current_user.id)
    if result is None:
        return GroupMessageReaders(read_count=0, total=0, count_only=False, read=[], unread=[])
    read, unread, n_read, total = result
    names = names_for(session, current_user.id, [*read, *unread])

    def person(uid: uuid.UUID) -> ReceiptPerson:
        name, page = names.get(uid, ("群成员", None))
        return ReceiptPerson(user_id=uid, name=name,
                             avatar_media_id=page.avatar_media_id if page else None)

    return GroupMessageReaders(
        read_count=n_read, total=total, count_only=total > 0 and not read and not unread,
        read=[person(uid) for uid in read], unread=[person(uid) for uid in unread],
    )


@router.get("/rooms/{room_id}/events")
def stream_room_events(
    room_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    last_event_id: int | None = Header(default=None, alias="Last-Event-ID"),
    after_seq: int | None = Query(default=None, ge=0),
    follow: bool = True,
) -> StreamingResponse:
    """Room events as SSE. The stream ends after SSE_ROOM_IDLE_SECONDS without
    new events; reconnect with Last-Event-ID (or after_seq) to continue."""
    start = max(last_event_id or 0, after_seq or 0)
    try:
        list_events(session, room_id=room_id, user_id=current_user.id, after_seq=start)
    except MessagingError as error:
        fail(error)
    user_id = current_user.id
    # Give the request's pooled connection back before streaming starts.
    session.close()

    def poll(cursor: int) -> Batch:
        with Session(engine) as event_session:
            try:
                events = list_events(
                    event_session, room_id=room_id, user_id=user_id, after_seq=cursor
                )
            except MessagingError:
                return Batch(done=True)
            frames = [
                Frame(id=event.seq, event=event.event_type, data=event.payload)
                for event in events
            ]
        return Batch(frames=frames, done=not follow)

    return event_stream_response(
        user_id=user_id,
        poll=poll,
        cursor=start,
        max_idle_cycles=idle_cycles(settings.SSE_ROOM_IDLE_SECONDS),
    )


@router.post(
    "/messages/{message_id}/reports",
    response_model=ReportPublic,
    status_code=status.HTTP_201_CREATED,
)
def post_report(
    message_id: uuid.UUID,
    payload: ReportCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> ReportPublic:
    rate_limit("reports", current_user.id, settings.RATE_LIMIT_REPORTS_PER_USER)
    try:
        report = create_report(
            session,
            message_id=message_id,
            reporter_id=current_user.id,
            data=payload,
        )
    except ModerationError as error:
        fail(error)
    return ReportPublic(**report.model_dump())


@router.post(
    "/communities/{community_id}/moderation-actions",
    response_model=ModerationActionPublic,
    status_code=status.HTTP_201_CREATED,
)
def post_moderation_action(
    community_id: uuid.UUID,
    payload: ModerationActionCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> ModerationActionPublic:
    try:
        action = apply_moderation_action(
            session,
            community_id=community_id,
            actor_id=current_user.id,
            data=payload,
        )
    except ModerationError as error:
        fail(error)
    return ModerationActionPublic(**action.model_dump())
