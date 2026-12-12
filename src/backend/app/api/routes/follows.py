import base64
import binascii
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import exists, tuple_
from sqlmodel import SQLModel, col, select

from app.api.deps import CurrentUser, SessionDep
from app.content.follows import (
    follow_counts,
    follow_exists,
    follow_user,
    is_blocked,
    is_mutual,
    mutual_count,
    unfollow_user,
)
from app.content.models import Follow
from app.content.service import hidden_author_ids, names_for
from app.core.config import settings
from app.core.ratelimit import rate_limit
from app.models import User

router = APIRouter(prefix="/users", tags=["follows"])


class FollowSummary(SQLModel):
    user_id: uuid.UUID
    following_count: int
    followers_count: int
    mutual_count: int = 0
    i_follow: bool
    follows_me: bool
    mutual: bool


class FollowUser(SQLModel):
    user_id: uuid.UUID
    handle: str | None = None
    display_name: str | None = None
    avatar_media_id: uuid.UUID | None = None
    followed_at: datetime
    i_follow: bool
    follows_me: bool


class FollowPage(SQLModel):
    items: list[FollowUser]
    next_cursor: str | None = None


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404, detail={"code": "USER_NOT_FOUND", "message": "User not found"}
    )


def _require_target(
    session: SessionDep, viewer: CurrentUser, user_id: uuid.UUID
) -> User:
    user = session.get(User, user_id)
    if user is None or not user.is_active:
        raise _not_found()
    if user.id != viewer.id and user.id in hidden_author_ids(session, viewer.id):
        raise _not_found()
    return user


def _summary(
    session: SessionDep, viewer: CurrentUser, user_id: uuid.UUID
) -> FollowSummary:
    following, followers = follow_counts(session, user_id)
    i_follow = user_id != viewer.id and follow_exists(session, viewer.id, user_id)
    follows_me = user_id != viewer.id and follow_exists(session, user_id, viewer.id)
    return FollowSummary(
        user_id=user_id,
        following_count=following,
        followers_count=followers,
        mutual_count=mutual_count(session, user_id),
        i_follow=i_follow,
        follows_me=follows_me,
        mutual=i_follow and follows_me,
    )


@router.put("/{user_id}/follow", response_model=FollowSummary)
def follow(
    session: SessionDep, current_user: CurrentUser, user_id: uuid.UUID
) -> FollowSummary:
    if user_id == current_user.id:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "CANNOT_FOLLOW_SELF",
                "message": "You cannot follow yourself",
            },
        )
    rate_limit("follows", current_user.id, settings.RATE_LIMIT_FOLLOWS_PER_USER)
    target = _require_target(session, current_user, user_id)
    # hidden_author_ids already covers blocks both ways; keep an explicit check for clarity.
    if is_blocked(session, current_user.id, target.id):
        raise _not_found()
    created = follow_user(session, current_user.id, target.id)
    if created and follow_exists(session, target.id, current_user.id):
        _greet_on_mutual(session, current_user.id, target.id)
    return _summary(session, current_user, target.id)


MUTUAL_GREETING = "我们已经互相关注了，开始聊天吧"


def _greet_on_mutual(session: SessionDep, actor_id: uuid.UUID, peer_id: uuid.UUID) -> None:
    """12-12 CTO: 互相关注后自动出现聊天，后关注的人发一句惯例开场白。只在对话还空着时发，
    取消再关注不会重复发；出错不影响关注本身。"""
    from app.messaging.contacts import (  # noqa: PLC0415
        ContactError,
        contact_view,
        open_mutual_contact,
    )
    from app.messaging.models import DirectConversation  # noqa: PLC0415
    from app.messaging.schemas import DirectMessageCreate  # noqa: PLC0415
    from app.messaging.service import (  # noqa: PLC0415
        MessagingError,
        send_direct_message,
    )

    try:
        relation = open_mutual_contact(session, actor_id=actor_id, peer_id=peer_id)
        conv_id = contact_view(session, relation, actor_id).conversation_id
        conv = session.get(DirectConversation, conv_id) if conv_id else None
        if conv is None or conv.next_message_seq > 0:
            return
        send_direct_message(
            session,
            conversation_id=conv.id,
            actor_id=actor_id,
            data=DirectMessageCreate(
                client_message_id=uuid.uuid5(conv.id, "mutual-greeting"),
                content=MUTUAL_GREETING,
            ),
        )
    except (ContactError, MessagingError):
        session.rollback()


@router.delete("/{user_id}/follow", response_model=FollowSummary)
def unfollow(
    session: SessionDep, current_user: CurrentUser, user_id: uuid.UUID
) -> FollowSummary:
    if user_id == current_user.id:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "CANNOT_FOLLOW_SELF",
                "message": "You cannot follow yourself",
            },
        )
    # Unfollowing is always allowed, even when the target is gone or blocked.
    unfollow_user(session, current_user.id, user_id)
    return _summary(session, current_user, user_id)


@router.get("/{user_id}/follows/summary", response_model=FollowSummary)
def follows_summary(
    session: SessionDep, current_user: CurrentUser, user_id: uuid.UUID
) -> FollowSummary:
    _require_target(session, current_user, user_id)
    return _summary(session, current_user, user_id)


def _decode(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if cursor is None:
        return None
    try:
        payload = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        stamp, identifier = payload.split("|", 1)
        return datetime.fromisoformat(stamp), uuid.UUID(identifier)
    except binascii.Error, UnicodeDecodeError, ValueError:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_FOLLOW_CURSOR", "message": "Invalid cursor"},
        )


def _encode(row: Follow) -> str:
    value = f"{row.created_at.isoformat()}|{row.id}".encode()
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _list(
    session: SessionDep,
    viewer: CurrentUser,
    user_id: uuid.UUID,
    direction: Literal["following", "followers"],
    cursor: str | None,
    limit: int,
    mutual: bool = False,
) -> FollowPage:
    owner = _require_target(session, viewer, user_id)
    if owner.id != viewer.id:
        setting = owner.follows_visibility
        allowed = setting == "ALL" or (
            setting == "MUTUAL" and is_mutual(session, viewer.id, owner.id)
        )
        if not allowed:
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "FOLLOWS_PRIVATE",
                    "message": "This user's follow lists are private",
                },
            )
    hidden = hidden_author_ids(session, viewer.id)
    if direction == "following":
        anchor_col, peer_col = col(Follow.follower_id), col(Follow.followee_id)
    else:
        anchor_col, peer_col = col(Follow.followee_id), col(Follow.follower_id)
    statement = (
        select(Follow)
        .join(User, col(User.id) == peer_col)
        .where(
            anchor_col == owner.id,
            col(User.is_active).is_(True),
        )
    )
    if hidden:
        statement = statement.where(peer_col.not_in(hidden))
    if mutual:  # 互相关注: only peers who follow the owner back
        back = Follow.__table__.alias("back")
        statement = statement.where(
            exists().where(back.c.follower_id == peer_col, back.c.followee_id == owner.id)
        )
    after = _decode(cursor)
    if after is not None:
        statement = statement.where(
            tuple_(col(Follow.created_at), col(Follow.id)) < after
        )
    rows = list(
        session.exec(
            statement.order_by(
                col(Follow.created_at).desc(), col(Follow.id).desc()
            ).limit(limit + 1)
        ).all()
    )
    page, more = rows[:limit], len(rows) > limit
    peers = [
        row.followee_id if direction == "following" else row.follower_id for row in page
    ]
    named = names_for(session, viewer.id, peers)
    i_follow = (
        set(
            session.exec(
                select(Follow.followee_id).where(
                    Follow.follower_id == viewer.id,
                    col(Follow.followee_id).in_(peers),
                )
            ).all()
        )
        if peers
        else set()
    )
    follows_me = (
        set(
            session.exec(
                select(Follow.follower_id).where(
                    Follow.followee_id == viewer.id,
                    col(Follow.follower_id).in_(peers),
                )
            ).all()
        )
        if peers
        else set()
    )
    items = []
    for row, peer in zip(page, peers, strict=True):
        name, profile = named[peer]
        items.append(
            FollowUser(
                user_id=peer,
                handle=profile.handle if profile else None,
                display_name=name,
                avatar_media_id=profile.avatar_media_id if profile else None,
                followed_at=row.created_at,
                i_follow=peer in i_follow,
                follows_me=peer in follows_me,
            )
        )
    return FollowPage(
        items=items, next_cursor=_encode(page[-1]) if more and page else None
    )


@router.get("/{user_id}/following", response_model=FollowPage)
def list_following(
    session: SessionDep,
    current_user: CurrentUser,
    user_id: uuid.UUID,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    mutual: bool = False,
) -> FollowPage:
    """``mutual=true``: only people who follow back (互相关注 / 好友)."""
    return _list(session, current_user, user_id, "following", cursor, limit, mutual)


@router.get("/{user_id}/followers", response_model=FollowPage)
def list_followers(
    session: SessionDep,
    current_user: CurrentUser,
    user_id: uuid.UUID,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=50),
) -> FollowPage:
    return _list(session, current_user, user_id, "followers", cursor, limit)
