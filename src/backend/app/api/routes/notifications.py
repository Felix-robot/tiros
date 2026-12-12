import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import exists, func, or_, tuple_, update
from sqlmodel import SQLModel, col, select

from app.agent.models import Connection, OutboxEvent, utc_now
from app.api.deps import CurrentUser, SessionDep
from app.community.models import Community, CommunityJoinRequest, CommunityMembership
from app.content.models import Comment, Follow, Post
from app.content.service import (
    decode_cursor,
    encode_cursor,
    hidden_author_ids,
    names_for,
)
from app.messaging.models import ContactRelation, DirectConversation, DirectMessage
from app.notifications.models import NotificationPreference, UserNotification

router = APIRouter(prefix="/notifications", tags=["notifications"])
EVENTS = {"INVITATION_SENT", "introduction.accepted", "direct_message.created", "message.created", "post.commented", "post.replied", "community.join_requested", "community.join_approved", "community.join_rejected", "contact.requested", "contact.accepted", "contact.declined", "contact.removed", "profile.insights.generated", "user.followed"}


class PreferenceUpdate(BaseModel):
    enabled: bool


class NotificationPublic(SQLModel):
    id: uuid.UUID
    event_id: uuid.UUID
    user_id: uuid.UUID
    event_type: str
    resource_id: uuid.UUID
    created_at: datetime
    read_at: datetime | None
    target_kind: Literal["contact_chat", "connection_chat"] | None = None
    target_id: uuid.UUID | None = None


@router.get("/me", response_model=list[NotificationPublic])
def list_my_notifications(session: SessionDep, current_user: CurrentUser) -> list[NotificationPublic]:
    active_group = exists().where(
        col(CommunityMembership.community_id) == col(UserNotification.resource_id),
        col(CommunityMembership.user_id) == current_user.id,
        col(CommunityMembership.status) == "ACTIVE",
    )
    notifications = list(session.exec(
        select(UserNotification)
        .where(
            UserNotification.user_id == current_user.id,
            or_(col(UserNotification.event_type) != "message.created", active_group),
        )
        .order_by(col(UserNotification.created_at).desc())
        .limit(100)
    ).all())
    result: list[NotificationPublic] = []
    for notification in notifications:
        item = NotificationPublic.model_validate(notification)
        if notification.event_type == "direct_message.created":
            message = session.get(DirectMessage, notification.resource_id)
            conversation = session.get(DirectConversation, message.conversation_id) if message else None
            if conversation and conversation.status == "ACTIVE":
                if conversation.contact_id:
                    item.target_kind, item.target_id = "contact_chat", conversation.contact_id
                elif conversation.connection_id:
                    item.target_kind, item.target_id = "connection_chat", conversation.connection_id
        result.append(item)
    return result


# 通知 page (12-12): what is listed there. Chat messages live in 消息, so
# message.created / direct_message.created are left out; so are the contact
# events nobody needs to see any more (declined / removed).
FEED_EVENTS = (
    "user.followed",
    "post.commented",
    "post.replied",
    "community.join_requested",
    "community.join_approved",
    "community.join_rejected",
    "contact.requested",
    "contact.accepted",
    "INVITATION_SENT",
    "introduction.accepted",
    "profile.insights.generated",
)
# 12-12 CTO: follow-type notices live in 消息 (新关注), comments and replies in 发现 (互动); not on 我.
POST_EVENTS = ("post.commented", "post.replied")
GROUPS: dict[str, tuple[str, ...]] = {
    "posts": POST_EVENTS,
    "social": tuple(e for e in FEED_EVENTS if e not in POST_EVENTS),
}


def _types(group: str | None) -> tuple[str, ...]:
    return GROUPS.get(group or "", FEED_EVENTS)


class NotificationItem(SQLModel):
    id: uuid.UUID
    event_type: str
    created_at: datetime
    read_at: datetime | None
    actor_id: uuid.UUID | None = None
    actor_name: str | None = None
    actor_handle: str | None = None
    actor_avatar_media_id: uuid.UUID | None = None
    i_follow: bool = False
    follows_me: bool = False
    post_id: uuid.UUID | None = None
    post_excerpt: str | None = None
    comment_excerpt: str | None = None
    community_id: uuid.UUID | None = None
    community_name: str | None = None


class NotificationFeed(SQLModel):
    items: list[NotificationItem]
    next_cursor: str | None = None
    unread: int = 0


class UnreadCount(SQLModel):
    unread: int
    social: int = 0
    posts: int = 0
    has_social: bool = False


def _excerpt(text: str | None, size: int = 60) -> str | None:
    if not text:
        return None
    flat = " ".join(text.split())
    return flat if len(flat) <= size else flat[: size - 1] + "…"


def _unread(session: SessionDep, user_id: uuid.UUID, group: str | None = None) -> int:
    return session.exec(
        select(func.count()).select_from(UserNotification).where(
            UserNotification.user_id == user_id,
            col(UserNotification.read_at).is_(None),
            col(UserNotification.event_type).in_(_types(group)),
        )
    ).one()


@router.get("/feed", response_model=NotificationFeed)
def notification_feed(
    session: SessionDep,
    current_user: CurrentUser,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    group: str | None = None,
) -> NotificationFeed:
    """通知: newest first, with who did it (name / avatar under the same rule
    as everywhere, follow state for 回关), the post and the group. A fixed
    number of queries per page, however many rows."""
    statement = select(UserNotification).where(
        UserNotification.user_id == current_user.id,
        col(UserNotification.event_type).in_(_types(group)),
    )
    if cursor:
        decoded = decode_cursor(cursor)
        if isinstance(decoded, uuid.UUID):
            raise HTTPException(status_code=400, detail={"code": "CURSOR_INVALID", "message": "分页参数无效，请刷新后重试"})
        at, ident = decoded
        statement = statement.where(
            tuple_(col(UserNotification.created_at), col(UserNotification.id)) < (at, ident)
        )
    rows = list(session.exec(
        statement.order_by(col(UserNotification.created_at).desc(), col(UserNotification.id).desc()).limit(limit + 1)
    ).all())
    page, more = rows[:limit], len(rows) > limit

    events = {
        event.id: event
        for event in session.exec(
            select(OutboxEvent).where(col(OutboxEvent.id).in_([n.event_id for n in page]))
        ).all()
    } if page else {}

    def ids_of(*types: str) -> list[uuid.UUID]:
        return [n.resource_id for n in page if n.event_type in types]

    comment_ids = [
        events[n.event_id].aggregate_id
        for n in page
        if n.event_type in {"post.commented", "post.replied"} and n.event_id in events
    ]
    comments = {
        c.id: c for c in session.exec(select(Comment).where(col(Comment.id).in_(comment_ids))).all()
    } if comment_ids else {}
    post_ids = ids_of("post.commented", "post.replied")
    posts = {
        p.id: p for p in session.exec(select(Post).where(col(Post.id).in_(post_ids))).all()
    } if post_ids else {}
    join_ids = ids_of("community.join_requested", "community.join_approved", "community.join_rejected")
    joins = {
        j.id: j for j in session.exec(select(CommunityJoinRequest).where(col(CommunityJoinRequest.id).in_(join_ids))).all()
    } if join_ids else {}
    communities = {
        c.id: c for c in session.exec(
            select(Community).where(col(Community.id).in_({j.community_id for j in joins.values()}))
        ).all()
    } if joins else {}
    contact_ids_ = ids_of("contact.requested", "contact.accepted")
    contacts = {
        c.id: c for c in session.exec(select(ContactRelation).where(col(ContactRelation.id).in_(contact_ids_))).all()
    } if contact_ids_ else {}
    conn_ids = ids_of("INVITATION_SENT", "introduction.accepted")
    conns = {
        c.id: c for c in session.exec(select(Connection).where(col(Connection.id).in_(conn_ids))).all()
    } if conn_ids else {}

    me = current_user.id
    items: list[NotificationItem] = []
    for n in page:
        item = NotificationItem(id=n.id, event_type=n.event_type, created_at=n.created_at, read_at=n.read_at)
        kind = n.event_type
        if kind == "user.followed":
            item.actor_id = n.resource_id
        elif kind in {"post.commented", "post.replied"}:
            event = events.get(n.event_id)
            comment = comments.get(event.aggregate_id) if event else None
            post = posts.get(n.resource_id)
            item.post_id = n.resource_id
            if comment is not None:
                item.actor_id = comment.author_id
                if comment.status == "PUBLISHED":
                    item.comment_excerpt = _excerpt(comment.body)
            if post is not None and post.status == "PUBLISHED":
                item.post_excerpt = _excerpt(post.body, 30)
        elif kind.startswith("community.join_"):
            join = joins.get(n.resource_id)
            if join is not None:
                item.community_id = join.community_id
                group = communities.get(join.community_id)
                item.community_name = group.name if group else None
                if kind == "community.join_requested":
                    item.actor_id = join.user_id
        elif kind in {"contact.requested", "contact.accepted"}:
            relation = contacts.get(n.resource_id)
            if relation is not None:
                item.actor_id = relation.recipient_id if relation.requester_id == me else relation.requester_id
        elif kind in {"INVITATION_SENT", "introduction.accepted"}:
            connection = conns.get(n.resource_id)
            if connection is not None:
                item.actor_id = connection.recipient_id if connection.requester_id == me else connection.requester_id
        items.append(item)

    hidden = hidden_author_ids(session, me)
    items = [i for i in items if i.actor_id is None or i.actor_id not in hidden]
    actors = {i.actor_id for i in items if i.actor_id is not None}
    named = names_for(session, me, actors)
    i_follow = set(session.exec(
        select(Follow.followee_id).where(Follow.follower_id == me, col(Follow.followee_id).in_(actors))
    ).all()) if actors else set()
    follows_me = set(session.exec(
        select(Follow.follower_id).where(Follow.followee_id == me, col(Follow.follower_id).in_(actors))
    ).all()) if actors else set()
    for item in items:
        if item.actor_id is None:
            continue
        name, profile = named.get(item.actor_id, ("", None))
        item.actor_name = name or None
        item.actor_handle = profile.handle if profile else None
        item.actor_avatar_media_id = profile.avatar_media_id if profile else None
        item.i_follow = item.actor_id in i_follow
        item.follows_me = item.actor_id in follows_me
    return NotificationFeed(
        items=items,
        next_cursor=encode_cursor(page[-1].created_at, page[-1].id) if more and page else None,
        unread=_unread(session, me, group),
    )


@router.get("/unread", response_model=UnreadCount)
def notification_unread(session: SessionDep, current_user: CurrentUser) -> UnreadCount:
    """Red dots (polled): social on 消息 (新关注), posts on 发现 (互动). has_social: 新关注 row shown at all."""
    has_social = session.exec(
        select(UserNotification.id).where(
            UserNotification.user_id == current_user.id,
            col(UserNotification.event_type).in_(GROUPS["social"]),
        ).limit(1)
    ).first() is not None
    social = _unread(session, current_user.id, "social")
    posts = _unread(session, current_user.id, "posts")
    return UnreadCount(unread=social + posts, social=social, posts=posts, has_social=has_social)


@router.post("/me:read_all", response_model=UnreadCount)
def mark_all_read(session: SessionDep, current_user: CurrentUser, group: str | None = None) -> UnreadCount:
    """Opening 通知 marks everything listed there as read."""
    session.execute(
        update(UserNotification)
        .where(
            col(UserNotification.user_id) == current_user.id,
            col(UserNotification.read_at).is_(None),
            col(UserNotification.event_type).in_(_types(group)),
        )
        .values(read_at=utc_now())
    )
    session.commit()
    return UnreadCount(unread=0)


@router.get("/preferences", response_model=list[NotificationPreference])
def list_preferences(session: SessionDep, current_user: CurrentUser) -> list[NotificationPreference]:
    return list(session.exec(
        select(NotificationPreference).where(NotificationPreference.user_id == current_user.id)
    ).all())


@router.put("/preferences/{event_type}", response_model=NotificationPreference)
def set_preference(event_type: str, data: PreferenceUpdate, session: SessionDep, current_user: CurrentUser) -> NotificationPreference:
    if event_type not in EVENTS:
        raise HTTPException(status_code=422, detail="Unsupported notification type")
    preference = session.exec(
        select(NotificationPreference).where(
            NotificationPreference.user_id == current_user.id,
            NotificationPreference.event_type == event_type,
        )
    ).first()
    if preference is None:
        preference = NotificationPreference(user_id=current_user.id, event_type=event_type)
    preference.enabled = data.enabled
    preference.updated_at = utc_now()
    session.add(preference)
    session.commit()
    session.refresh(preference)
    return preference


@router.post("/me/{notification_id}:read", response_model=NotificationPublic)
def mark_read(notification_id: uuid.UUID, session: SessionDep, current_user: CurrentUser) -> UserNotification:
    notification = session.get(UserNotification, notification_id)
    if notification is None or notification.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    if notification.read_at is None:
        notification.read_at = utc_now()
        session.add(notification)
        session.commit()
        session.refresh(notification)
    return notification
