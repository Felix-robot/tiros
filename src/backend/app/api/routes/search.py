import base64
import binascii
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import or_, tuple_
from sqlmodel import col, select

from app.api.deps import CurrentUser, SessionDep
from app.community.models import Community, CommunityMembership
from app.content.media import MediaObject, MessageAttachment
from app.content.models import Channel, Post
from app.content.profiles import PublicProfile
from app.content.service import hidden_author_ids, related_people_ids, visible_posts
from app.messaging.models import CommunityMessage, CommunityRoom, DirectMessage
from app.messaging.service import list_direct_conversations
from app.messaging.share import message_display_text

router = APIRouter(prefix="/search", tags=["search"])
SearchCategory = Literal["ALL", "PEOPLE", "COMMUNITIES", "CHANNELS", "POSTS", "MESSAGES", "FILES"]
KINDS: tuple[SearchCategory, ...] = ("PEOPLE", "COMMUNITIES", "CHANNELS", "POSTS", "MESSAGES", "FILES")


class SearchItem(BaseModel):
    kind: SearchCategory
    id: uuid.UUID
    title: str
    excerpt: str
    created_at: datetime
    target_id: uuid.UUID | None = None
    target_kind: Literal["COMMUNITY", "CONVERSATION"] | None = None
    handle: str | None = None
    reason: str
    cursor_id: uuid.UUID | None = None


class SearchPage(BaseModel):
    category: SearchCategory
    items: list[SearchItem]
    next_cursor: str | None = None


def _needle(raw: str) -> str:
    escaped = raw.strip().replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def _decode(cursor: str | None) -> tuple[datetime, uuid.UUID] | None:
    if cursor is None:
        return None
    try:
        payload = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
        stamp, identifier = payload.split("|", 1)
        return datetime.fromisoformat(stamp), uuid.UUID(identifier)
    except (binascii.Error, UnicodeDecodeError, ValueError):
        raise HTTPException(status_code=422, detail={"code": "INVALID_SEARCH_CURSOR", "message": "Invalid search cursor"})


def _encode(item: SearchItem) -> str:
    value = f"{item.created_at.isoformat()}|{item.cursor_id or item.id}".encode()
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


def _page(category: SearchCategory, items: list[SearchItem], limit: int) -> SearchPage:
    ordered = sorted(items, key=lambda item: (item.created_at, item.cursor_id or item.id), reverse=True)
    return SearchPage(category=category, items=ordered[:limit],
                      next_cursor=_encode(ordered[limit - 1]) if len(ordered) > limit else None)


def _search_one(session: SessionDep, current_user: CurrentUser, category: SearchCategory,
                needle: str, after: tuple[datetime, uuid.UUID] | None, limit: int) -> SearchPage:
    hidden = hidden_author_ids(session, current_user.id)
    if category == "PEOPLE":
        # 「@handle」 finds that Tiros 号.
        bare = "%" + needle[1:].lstrip("@＠")
        needle = bare if bare != "%%" else needle
        related = related_people_ids(session, current_user.id)
        profile_statement = select(PublicProfile).where(
            PublicProfile.visibility == "PUBLIC",
            or_(col(PublicProfile.search_visible).is_(True), col(PublicProfile.user_id).in_(related)),
            col(PublicProfile.user_id).not_in(hidden),
            or_(col(PublicProfile.handle).ilike(needle, escape="!"),
                col(PublicProfile.display_name).ilike(needle, escape="!"),
                col(PublicProfile.bio).ilike(needle, escape="!"),
                col(PublicProfile.institution).ilike(needle, escape="!")),
        )
        if after:
            profile_statement = profile_statement.where(tuple_(col(PublicProfile.created_at), col(PublicProfile.id)) < after)
        profile_rows = session.exec(profile_statement.order_by(col(PublicProfile.created_at).desc(), col(PublicProfile.id).desc())
                            .limit(limit + 1)).all()
        return _page(category, [SearchItem(kind=category, id=row.id, title=row.display_name,
            excerpt=((row.institution + " · 自填机构；" if row.institution else "") + row.bio)[:200],
            created_at=row.created_at, handle=row.handle, reason="公开且允许搜索的主页")
            for row in profile_rows], limit)
    if category == "COMMUNITIES":
        community_statement = select(Community).join(CommunityMembership,
            col(CommunityMembership.community_id) == col(Community.id)).where(
            CommunityMembership.user_id == current_user.id, CommunityMembership.status == "ACTIVE",
            Community.status == "ACTIVE",
            or_(col(Community.name).ilike(needle, escape="!"),
                col(Community.description).ilike(needle, escape="!")),
        )
        if after:
            community_statement = community_statement.where(tuple_(col(Community.created_at), col(Community.id)) < after)
        community_rows = session.exec(community_statement.order_by(col(Community.created_at).desc(), col(Community.id).desc())
                            .limit(limit + 1)).all()
        return _page(category, [SearchItem(kind=category, id=row.id, title=row.name,
            excerpt=(row.description or "")[:200], created_at=row.created_at,
            reason="已加入的群聊") for row in community_rows], limit)
    if category == "CHANNELS":
        channel_statement = select(Channel).where(Channel.status == "ACTIVE",
            or_(col(Channel.name).ilike(needle, escape="!"),
                col(Channel.description).ilike(needle, escape="!"),
                col(Channel.slug).ilike(needle, escape="!")))
        if after:
            channel_statement = channel_statement.where(tuple_(col(Channel.created_at), col(Channel.id)) < after)
        channel_rows = session.exec(channel_statement.order_by(col(Channel.created_at).desc(), col(Channel.id).desc())
                            .limit(limit + 1)).all()
        return _page(category, [SearchItem(kind=category, id=row.id, title=row.name,
            excerpt=row.description[:200], created_at=row.created_at,
            reason="公开频道") for row in channel_rows], limit)
    if category == "POSTS":
        post_statement = visible_posts(session, current_user).where(col(Post.body).ilike(needle, escape="!"))
        if after:
            post_statement = post_statement.where(tuple_(col(Post.created_at), col(Post.id)) < after)
        post_rows = session.exec(post_statement.order_by(col(Post.created_at).desc(), col(Post.id).desc())
                            .limit(limit + 1)).all()
        return _page(category, [SearchItem(kind=category, id=row.id, title=' '.join(row.body.split())[:80],
            excerpt=row.body[:200], created_at=row.created_at, reason="有权查看的帖子")
            for row in post_rows], limit)
    if category == "MESSAGES":
        group_message_statement = select(CommunityMessage).join(CommunityRoom,
            col(CommunityMessage.room_id) == col(CommunityRoom.id)).join(Community,
            col(CommunityMessage.community_id) == col(Community.id)).join(CommunityMembership,
            col(CommunityMembership.community_id) == col(Community.id)).where(
            CommunityMembership.user_id == current_user.id, CommunityMembership.status == "ACTIVE",
            Community.status == "ACTIVE", CommunityRoom.status == "ACTIVE",
            col(CommunityMessage.deleted_at).is_(None), CommunityMessage.moderation_status == "VISIBLE",
            col(CommunityMessage.sender_id).not_in(hidden),
            col(CommunityMessage.content).ilike(needle, escape="!"),
            or_(col(Community.history_visible_to_new_members).is_(True),
                col(CommunityMessage.created_at) >= col(CommunityMembership.joined_at)),
        )
        if after:
            group_message_statement = group_message_statement.where(tuple_(col(CommunityMessage.created_at), col(CommunityMessage.id)) < after)
        group_message_rows = session.exec(group_message_statement.order_by(col(CommunityMessage.created_at).desc(),
                                                col(CommunityMessage.id).desc()).limit(limit + 1)).all()
        conversations = [item.id for item in list_direct_conversations(session, user_id=current_user.id)]
        direct_message_rows: list[DirectMessage] = []
        if conversations:
            direct_message_statement = select(DirectMessage).where(
                col(DirectMessage.conversation_id).in_(conversations),
                col(DirectMessage.deleted_at).is_(None),
                col(DirectMessage.content).ilike(needle, escape="!"),
            )
            if after:
                direct_message_statement = direct_message_statement.where(tuple_(col(DirectMessage.created_at), col(DirectMessage.id)) < after)
            direct_message_rows = list(session.exec(direct_message_statement.order_by(col(DirectMessage.created_at).desc(),
                col(DirectMessage.id).desc()).limit(limit + 1)).all())
        return _page(category, [SearchItem(kind=category, id=row.id, title=message_display_text(row.content, row.content_json)[:80],
            excerpt=message_display_text(row.content, row.content_json)[:200], created_at=row.created_at,
            target_id=row.community_id, target_kind="COMMUNITY",
            reason="已加入群聊中的消息") for row in group_message_rows] +
            [SearchItem(kind=category, id=row.id, title=message_display_text(row.content, row.content_json)[:80],
            excerpt=message_display_text(row.content, row.content_json)[:200], created_at=row.created_at,
            target_id=row.conversation_id, target_kind="CONVERSATION",
            reason="已同意的私信") for row in direct_message_rows], limit)
    if category == "FILES":
        group_file_statement = select(MessageAttachment).join(CommunityMessage,
            col(MessageAttachment.community_message_id) == col(CommunityMessage.id)).join(CommunityRoom,
            col(CommunityMessage.room_id) == col(CommunityRoom.id)).join(Community,
            col(CommunityMessage.community_id) == col(Community.id)).join(CommunityMembership,
            col(CommunityMembership.community_id) == col(Community.id)).join(MediaObject,
            col(MessageAttachment.media_id) == col(MediaObject.id)).where(
            CommunityMembership.user_id == current_user.id, CommunityMembership.status == "ACTIVE",
            Community.status == "ACTIVE", CommunityRoom.status == "ACTIVE",
            col(CommunityMessage.deleted_at).is_(None), CommunityMessage.moderation_status == "VISIBLE",
            col(CommunityMessage.sender_id).not_in(hidden), MediaObject.status == "READY",
            col(MediaObject.filename).ilike(needle, escape="!"),
            or_(col(Community.history_visible_to_new_members).is_(True),
                col(CommunityMessage.created_at) >= col(CommunityMembership.joined_at)),
        )
        if after:
            group_file_statement = group_file_statement.where(tuple_(col(MessageAttachment.created_at), col(MessageAttachment.id)) < after)
        group_file_rows = session.exec(group_file_statement.order_by(col(MessageAttachment.created_at).desc(),
                                                col(MessageAttachment.id).desc()).limit(limit + 1)).all()
        conversations = [item.id for item in list_direct_conversations(session, user_id=current_user.id)]
        direct_file_rows: list[MessageAttachment] = []
        if conversations:
            direct_file_statement = select(MessageAttachment).join(DirectMessage,
                col(MessageAttachment.direct_message_id) == col(DirectMessage.id)).join(MediaObject,
                col(MessageAttachment.media_id) == col(MediaObject.id)).where(
                col(DirectMessage.conversation_id).in_(conversations),
                col(DirectMessage.deleted_at).is_(None), MediaObject.status == "READY",
                col(MediaObject.filename).ilike(needle, escape="!"),
            )
            if after:
                direct_file_statement = direct_file_statement.where(tuple_(col(MessageAttachment.created_at), col(MessageAttachment.id)) < after)
            direct_file_rows = list(session.exec(direct_file_statement.order_by(col(MessageAttachment.created_at).desc(),
                col(MessageAttachment.id).desc()).limit(limit + 1)).all())
        items: list[SearchItem] = []
        for row in [*group_file_rows, *direct_file_rows]:
            media = session.get(MediaObject, row.media_id)
            assert media is not None
            target_kind: Literal["COMMUNITY", "CONVERSATION"]
            if row.community_message_id:
                community_message = session.get(CommunityMessage, row.community_message_id)
                assert community_message is not None
                target_id, reason, target_kind = community_message.community_id, "已加入群聊中的文件", "COMMUNITY"
            else:
                direct_message = session.get(DirectMessage, row.direct_message_id)
                assert direct_message is not None
                target_id, reason, target_kind = direct_message.conversation_id, "已同意的私信文件", "CONVERSATION"
            items.append(SearchItem(kind=category, id=media.id, title=media.filename,
                excerpt=media.mime_type, created_at=row.created_at, target_id=target_id,
                target_kind=target_kind, reason=reason, cursor_id=row.id))
        return _page(category, items, limit)
    raise ValueError(category)


@router.get("", response_model=SearchPage)
def search_all(session: SessionDep, current_user: CurrentUser,
               q: str = Query(min_length=2, max_length=80),
               category: SearchCategory = "ALL", cursor: str | None = Query(default=None, max_length=160),
               limit: int = Query(default=20, ge=1, le=50)) -> SearchPage:
    needle = _needle(q)
    if needle == "%%":
        raise HTTPException(status_code=422, detail={"code": "SEARCH_QUERY_EMPTY", "message": "Search query is empty"})
    if category == "ALL":
        if cursor:
            raise HTTPException(status_code=422, detail={"code": "SEARCH_CURSOR_REQUIRES_CATEGORY", "message": "Select a category to paginate"})
        items: list[SearchItem] = []
        for kind in KINDS:
            items.extend(_search_one(session, current_user, kind, needle, None, min(limit, 10)).items)
        return SearchPage(category=category, items=items)
    return _search_one(session, current_user, category, needle, _decode(cursor), limit)
