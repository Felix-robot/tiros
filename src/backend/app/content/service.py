import uuid
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_
from sqlmodel import Session, col, select
from sqlmodel.sql.expression import SelectOfScalar

from app.agent.models import Connection, UserBlock
from app.content.models import Channel, ChannelMembership, Follow, Post, PostAudience
from app.content.profiles import PublicProfile
from app.messaging.models import ContactRelation
from app.models import User


def hidden_author_ids(session: Session, viewer_id: uuid.UUID) -> set[uuid.UUID]:
    blocks = session.exec(
        select(UserBlock).where(
            or_(col(UserBlock.blocker_id) == viewer_id, col(UserBlock.blocked_id) == viewer_id)
        )
    ).all()
    return {
        block.blocked_id if block.blocker_id == viewer_id else block.blocker_id
        for block in blocks
    }


def contact_ids(session: Session, viewer_id: uuid.UUID) -> set[uuid.UUID]:
    connections = session.exec(
        select(Connection).where(
            Connection.status == "ACCEPTED",
            or_(col(Connection.requester_id) == viewer_id, col(Connection.recipient_id) == viewer_id),
        )
    ).all()
    connected = {
        connection.recipient_id
        if connection.requester_id == viewer_id
        else connection.requester_id
        for connection in connections
    }
    relations = session.exec(select(ContactRelation).where(
        ContactRelation.status == "ACCEPTED",
        or_(col(ContactRelation.requester_id) == viewer_id, col(ContactRelation.recipient_id) == viewer_id),
    )).all()
    # 12-12: 互相关注 = 好友, so 仅联系人可见 also reaches people I follow mutually.
    mutual = set(session.exec(select(Follow.followee_id).where(
        Follow.follower_id == viewer_id,
        col(Follow.followee_id).in_(select(Follow.follower_id).where(Follow.followee_id == viewer_id)),
    )).all())
    return connected | mutual | {
        relation.recipient_id if relation.requester_id == viewer_id else relation.requester_id
        for relation in relations
    }


POST_VISIBILITIES = ("PUBLIC", "CONTACTS", "MUTUAL", "SELF", "ONLY", "EXCEPT")
AUDIENCE_VISIBILITIES = ("ONLY", "EXCEPT")


def visible_posts(session: Session, viewer: User) -> SelectOfScalar[Post]:
    """Published posts the viewer may read, as one SQL filter (applied before any pagination).

    PUBLIC 公开 · MUTUAL 互相关注可见（旧值 CONTACTS 同）· SELF 仅自己 ·
    ONLY 只给谁看 (author + listed users) · EXCEPT 不给谁看 (everyone but listed users).
    The author always sees their own posts; blocked pairs never see each other's.
    """
    hidden = hidden_author_ids(session, viewer.id)
    i_follow = select(Follow.followee_id).where(Follow.follower_id == viewer.id)
    follows_me = select(Follow.follower_id).where(Follow.followee_id == viewer.id)
    in_audience = exists().where(
        col(PostAudience.post_id) == col(Post.id), col(PostAudience.user_id) == viewer.id,
    )
    not_hidden = col(Post.author_id).not_in(hidden)
    statement = select(Post).where(
        Post.status == "PUBLISHED",
        or_(
            col(Post.author_id) == viewer.id,
            and_(col(Post.visibility) == "PUBLIC", not_hidden),
            # CONTACTS 是 12-12 前的旧值（迁移 chn3a1b2c3d4 已改成 MUTUAL），按同一规则处理
            and_(col(Post.visibility).in_(("CONTACTS", "MUTUAL")), not_hidden,
                 col(Post.author_id).in_(i_follow), col(Post.author_id).in_(follows_me)),
            and_(col(Post.visibility) == "ONLY", not_hidden, in_audience),
            and_(col(Post.visibility) == "EXCEPT", not_hidden, ~in_audience),
        ),
    )
    return statement


CURSOR_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def encode_cursor(at: datetime, item_id: uuid.UUID) -> str:
    """A list position, (time, id), that stays valid when the item behind it
    is deleted or hidden later."""
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    return f"{(at - CURSOR_EPOCH) // timedelta(microseconds=1)}.{item_id.hex}"


def decode_cursor(value: str) -> tuple[datetime, uuid.UUID] | uuid.UUID:
    """(time, id) for a cursor from ``encode_cursor``; an older cursor (a post
    id) comes back as that id for the caller to look up."""
    stamp, dot, ident = value.partition(".")
    try:
        if dot:
            return CURSOR_EPOCH + timedelta(microseconds=int(stamp)), uuid.UUID(hex=ident)
        return uuid.UUID(value)
    except (ValueError, OverflowError):
        raise HTTPException(status_code=400, detail={"code": "CURSOR_INVALID", "message": "分页参数无效，请刷新后重试"})


def post_position(session: Session, viewer: User, cursor: str) -> tuple[datetime, uuid.UUID]:
    decoded = decode_cursor(cursor)
    if isinstance(decoded, uuid.UUID):
        anchor = require_visible_post(session, viewer, decoded)
        return anchor.created_at, anchor.id
    return decoded


def require_visible_post(session: Session, viewer: User, post_id: uuid.UUID) -> Post:
    post: Post | None = session.exec(visible_posts(session, viewer).where(Post.id == post_id)).first()
    if post is None:
        raise HTTPException(status_code=404, detail={"code": "POST_NOT_FOUND", "message": "Post not found"})
    return post


def require_active_channel(session: Session, channel_id: uuid.UUID) -> Channel:
    channel = session.get(Channel, channel_id)
    if channel is None or channel.status != "ACTIVE":
        raise HTTPException(status_code=404, detail={"code": "CHANNEL_NOT_FOUND", "message": "Channel not found"})
    return channel


def require_membership(session: Session, channel_id: uuid.UUID, user_id: uuid.UUID) -> None:
    membership = session.exec(
        select(ChannelMembership).where(
            ChannelMembership.channel_id == channel_id,
            ChannelMembership.user_id == user_id,
        )
    ).first()
    if membership is None:
        raise HTTPException(status_code=403, detail={"code": "CHANNEL_MEMBERSHIP_REQUIRED", "message": "Join the channel first"})


def visible_public_profiles(
    session: Session,
    viewer_id: uuid.UUID,
    user_ids: Iterable[uuid.UUID],
    *,
    recommend: bool = False,
) -> dict[uuid.UUID, PublicProfile]:
    """The public pages of these people the viewer may see on a card: PUBLIC,
    not blocked either way, and with ``recommend`` also recommend_visible.
    Your own page is always yours to see."""

    wanted = set(user_ids)
    if not wanted:
        return {}
    hidden = hidden_author_ids(session, viewer_id)
    rows = session.exec(
        select(PublicProfile).where(col(PublicProfile.user_id).in_(wanted))
    ).all()
    return {
        row.user_id: row
        for row in rows
        if row.user_id == viewer_id
        or (
            row.visibility == "PUBLIC"
            and row.user_id not in hidden
            and (row.recommend_visible or not recommend)
        )
    }


def related_people_ids(session: Session, viewer_id: uuid.UUID) -> set[uuid.UUID]:
    """People the viewer already has something open with: a contact request
    either way (pending or accepted) or a connection (pending or accepted).
    Search shows them even when they turned 允许被搜索 off, so a request you
    sent can be found again (shown as 已申请)."""

    related: set[uuid.UUID] = set()
    for low, high in session.exec(select(ContactRelation.user_low_id, ContactRelation.user_high_id).where(
        or_(ContactRelation.user_low_id == viewer_id, ContactRelation.user_high_id == viewer_id),
        col(ContactRelation.status).in_(("PENDING", "ACCEPTED")),
    )).all():
        related.add(high if low == viewer_id else low)
    for requester, recipient in session.exec(select(Connection.requester_id, Connection.recipient_id).where(
        or_(Connection.requester_id == viewer_id, Connection.recipient_id == viewer_id),
        col(Connection.status).in_(("PENDING", "ACCEPTED")),
    )).all():
        related.add(recipient if requester == viewer_id else requester)
    related.discard(viewer_id)
    return related


def search_needle(q: str) -> str:
    """``ilike`` pattern (escape ``!``) for a people search: trimmed, a
    leading @ (as in @handle) dropped, wildcards escaped."""

    text = q.strip().lstrip("@＠").strip()
    escaped = text.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def fallback_name(user_id: uuid.UUID) -> str:
    return f"用户 {str(user_id)[:8]}"


def name_of(user_id: uuid.UUID, page: PublicProfile | None, user: User | None) -> str:
    """The one name rule for showing a person anywhere (posts, comments,
    cards, contacts, chats, their page): the public page's display name when
    the viewer may see that page, else the account's full name, else the
    Tiros 号, else 「用户 xxxxxxxx」. ``page`` must already be filtered to
    what the viewer may see (``visible_public_profiles``)."""

    for value in (
        page.display_name if page else None,
        user.full_name if user else None,
        page.handle if page else None,
    ):
        if value and value.strip():
            return value.strip()
    return fallback_name(user_id)


def names_for(
    session: Session, viewer_id: uuid.UUID, user_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, tuple[str, PublicProfile | None]]:
    """``name_of`` for several people at once, with the page it used (for
    handle and avatar; None when the viewer may not see one)."""

    wanted = set(user_ids)
    if not wanted:
        return {}
    pages = visible_public_profiles(session, viewer_id, wanted)
    users = {
        user.id: user
        for user in session.exec(select(User).where(col(User.id).in_(wanted))).all()
    }
    return {
        user_id: (name_of(user_id, pages.get(user_id), users.get(user_id)), pages.get(user_id))
        for user_id in wanted
    }


def avatars_for(
    session: Session, viewer_id: uuid.UUID, user_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID | None]:
    """The avatar each person shows to ``viewer_id``: their public page's
    avatar when the viewer may see that page (the same rule as ``name_of``),
    else None (the client draws the letter placeholder)."""

    wanted = set(user_ids)
    if not wanted:
        return {}
    pages = visible_public_profiles(session, viewer_id, wanted)
    return {
        user_id: (pages[user_id].avatar_media_id if user_id in pages else None)
        for user_id in wanted
    }
