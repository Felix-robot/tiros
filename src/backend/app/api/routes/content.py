import re
import uuid

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from sqlalchemy import exists, func, or_, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from app.agent.models import OutboxEvent, utc_now
from app.api.deps import CurrentUser, SessionDep
from app.billing import plans as P
from app.community import org as O
from app.community.models import Community, CommunityMembership
from app.compliance.moderation import check_texts
from app.content.channel_topics import interest_channel_ids, tag_post
from app.content.supply_demand import (
    extract_post_supply_demand,
    post_supply_demand_view,
)
from app.content.media import MediaObject, PostMedia
from app.content.models import (
    Channel,
    ChannelMembership,
    Comment,
    CommentReaction,
    Post,
    PostAudience,
    PostBookmark,
    PostChannelTag,
    PostReaction,
    PostTopic,
)
from app.content.profiles import PublicProfile
from app.content.schemas import (
    ChannelCreate,
    ChannelPin,
    ChannelPublic,
    CommentCreate,
    CommentPublic,
    MediaPublic,
    PostCreate,
    PostPublic,
)
from app.content.service import (
    AUDIENCE_VISIBILITIES,
    decode_cursor,
    encode_cursor,
    hidden_author_ids,
    names_for,
    post_position,
    require_active_channel,
    require_membership,
    require_visible_post,
    visible_posts,
)
from app.core.config import settings
from app.core.ratelimit import rate_limit
from app.models import User
from app.stickers.content import (
    comment_sticker_media,
    link_content_stickers,
    post_sticker_media,
)

router = APIRouter(tags=["content"])
TOPIC_PATTERN = re.compile(r"(?<!\w)#([\w\u4e00-\u9fff]{1,40})", re.UNICODE)


def topics_in(body: str) -> list[str]:
    return list(dict.fromkeys(match.group(1).casefold() for match in TOPIC_PATTERN.finditer(body)))[:20]


def shown_comment_clauses(hidden: set[uuid.UUID]):  # noqa: ANN201
    """The one rule for which comments a viewer sees, shared by the comment
    list and every ``comment_count`` (so the number on a post always matches
    what its page shows). Returns ``(counted, listed)``:

    - counted: PUBLISHED, author not blocked either way, and a reply only
      while its thread's top comment is still shown (published, or deleted
      but kept as 「该评论已删除」) and its author is not blocked;
    - listed: counted, plus deleted top comments that still have a counted
      reply (shown as 「该评论已删除」, not counted).
    """
    parent = aliased(Comment)
    reply = aliased(Comment)
    shown_parent = exists().where(
        parent.id == Comment.parent_id, col(parent.status).in_(("PUBLISHED", "DELETED")),
        col(parent.author_id).not_in(hidden),
    )
    counted = ((Comment.status == "PUBLISHED") & col(Comment.author_id).not_in(hidden)
               & (col(Comment.parent_id).is_(None) | shown_parent))
    live_reply = exists().where(
        reply.parent_id == Comment.id, reply.status == "PUBLISHED", col(reply.author_id).not_in(hidden),
    )
    listed = counted | ((Comment.status == "DELETED") & col(Comment.parent_id).is_(None)
                        & col(Comment.author_id).not_in(hidden) & live_reply)
    return counted, listed


def posts_public(session: SessionDep, viewer: CurrentUser, posts: list[Post]) -> list[PostPublic]:
    """``PostPublic`` for a page of posts with a fixed number of queries (not
    a dozen per post)."""
    if not posts:
        return []
    ids = [post.id for post in posts]
    hidden = hidden_author_ids(session, viewer.id)
    names = names_for(session, viewer.id, {post.author_id for post in posts})
    like_counts = dict(session.exec(
        select(PostReaction.post_id, func.count()).where(col(PostReaction.post_id).in_(ids))
        .group_by(col(PostReaction.post_id))
    ).all())
    counted, _ = shown_comment_clauses(hidden)
    comment_counts = dict(session.exec(
        select(Comment.post_id, func.count()).where(col(Comment.post_id).in_(ids), counted)
        .group_by(col(Comment.post_id))
    ).all())
    liked = set(session.exec(select(PostReaction.post_id).where(
        col(PostReaction.post_id).in_(ids), PostReaction.user_id == viewer.id,
    )).all())
    bookmarked = set(session.exec(select(PostBookmark.post_id).where(
        col(PostBookmark.post_id).in_(ids), PostBookmark.user_id == viewer.id,
    )).all())
    topics: dict[uuid.UUID, list[str]] = {}
    for post_id, slug in session.exec(select(PostTopic.post_id, PostTopic.slug).where(
        col(PostTopic.post_id).in_(ids),
    ).order_by(col(PostTopic.slug))).all():
        topics.setdefault(post_id, []).append(slug)
    media: dict[uuid.UUID, list[MediaPublic]] = {}
    for post_id, item in session.exec(
        select(PostMedia.post_id, MediaObject).join(MediaObject, col(PostMedia.media_id) == col(MediaObject.id))
        .where(col(PostMedia.post_id).in_(ids)).order_by(col(PostMedia.position))
    ).all():
        media.setdefault(post_id, []).append(MediaPublic(id=item.id, mime_type=item.mime_type))
    audiences: dict[uuid.UUID, list[uuid.UUID]] = {}
    own_audience = [post.id for post in posts
                    if post.author_id == viewer.id and post.visibility in AUDIENCE_VISIBILITIES]
    if own_audience:
        for post_id, user_id in session.exec(select(PostAudience.post_id, PostAudience.user_id).where(
            col(PostAudience.post_id).in_(own_audience),
        ).order_by(col(PostAudience.user_id))).all():
            audiences.setdefault(post_id, []).append(user_id)
    out = []
    for post in posts:
        author_name, author = names[post.author_id]
        out.append(PostPublic(
            id=post.id, author_id=post.author_id,
            author_name=author_name,
            author_handle=author.handle if author else None,
            author_avatar_media_id=author.avatar_media_id if author else None,
            author_institution=(author.institution or None) if author else None,
            channel_id=post.channel_id,
            body=post.body, visibility=post.visibility,
            audience_user_ids=audiences.get(post.id, []) if post.id in own_audience else None,
            version=post.version,
            created_at=post.created_at, like_count=like_counts.get(post.id, 0),
            comment_count=comment_counts.get(post.id, 0),
            liked=post.id in liked, bookmarked=post.id in bookmarked, topics=topics.get(post.id, []),
            media=media.get(post.id, []),
            ai_declared=post.ai_declared,
            content_json=_client_content_json(post.content_json),
            supply_demand=post_supply_demand_view(post.body, post.content_json),
        ))
    return out


def _client_content_json(
    value: dict[str, object] | None,
) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    cleaned = {k: v for k, v in value.items() if k != "supply_demand"}
    return cleaned or None


def post_public(session: SessionDep, viewer: CurrentUser, post: Post) -> PostPublic:
    return posts_public(session, viewer, [post])[0]


def post_audience(session: SessionDep, post_id: uuid.UUID) -> list[uuid.UUID]:
    return list(session.exec(select(PostAudience.user_id).where(
        PostAudience.post_id == post_id,
    ).order_by(col(PostAudience.user_id))).all())


def same_post_request(session: SessionDep, post: Post, data: PostCreate) -> bool:
    return (post.body == data.body and post.channel_id == data.channel_id
            and post.visibility == data.visibility and post.ai_declared == data.ai_declared
            and _client_content_json(post.content_json) == data.content_json
            and set(post_audience(session, post.id)) == set(data.audience_user_ids))


def validate_audience(session: SessionDep, audience: list[uuid.UUID]) -> None:
    if not audience:
        return
    found = set(session.exec(select(User.id).where(col(User.id).in_(audience))).all())
    if found != set(audience):
        raise HTTPException(status_code=400, detail={"code": "POST_AUDIENCE_USER_NOT_FOUND",
                                                     "message": "Some audience users do not exist"})


DELETED_COMMENT_TEXT = "该评论已删除"


def comments_public(session: SessionDep, viewer: CurrentUser, comments: list[Comment]) -> list[CommentPublic]:
    """``CommentPublic`` for a list of comments with a fixed number of queries:
    likes, my likes, names/avatars and pictures are each read once for the
    whole list (it used to be five queries per comment)."""
    if not comments:
        return []
    ids = [comment.id for comment in comments]
    like_counts = dict(session.exec(
        select(CommentReaction.comment_id, func.count()).where(col(CommentReaction.comment_id).in_(ids))
        .group_by(col(CommentReaction.comment_id))
    ).all())
    liked = set(session.exec(select(CommentReaction.comment_id).where(
        col(CommentReaction.comment_id).in_(ids), CommentReaction.user_id == viewer.id,
    )).all())
    names = names_for(session, viewer.id, {comment.author_id for comment in comments})
    media_ids = {comment.media_id for comment in comments if comment.media_id and comment.status == "PUBLISHED"}
    media = {item.id: item for item in session.exec(
        select(MediaObject).where(col(MediaObject.id).in_(media_ids))
    ).all()} if media_ids else {}
    out = []
    for comment in comments:
        author_name, author = names[comment.author_id]
        deleted = comment.status != "PUBLISHED"
        item = media.get(comment.media_id) if comment.media_id and not deleted else None
        out.append(CommentPublic(
            id=comment.id, post_id=comment.post_id, author_id=comment.author_id,
            parent_id=comment.parent_id, body=DELETED_COMMENT_TEXT if deleted else comment.body,
            created_at=comment.created_at, like_count=like_counts.get(comment.id, 0), liked=comment.id in liked,
            author_display_name=author_name,
            author_handle=author.handle if author else None,
            author_avatar_media_id=author.avatar_media_id if author else None,
            media=[MediaPublic(id=item.id, mime_type=item.mime_type)] if item and item.status == "READY" else [],
            content_json=None if deleted else comment.content_json,
            deleted=deleted,
        ))
    return out


def comment_public(session: SessionDep, viewer: CurrentUser, comment: Comment) -> CommentPublic:
    return comments_public(session, viewer, [comment])[0]


def channels_public(session: SessionDep, viewer: CurrentUser, channels: list[Channel]) -> list[ChannelPublic]:
    """``ChannelPublic`` for a list of channels with a fixed number of queries."""
    if not channels:
        return []
    ids = [c.id for c in channels]
    joined = set(session.exec(select(ChannelMembership.channel_id).where(
        ChannelMembership.user_id == viewer.id, col(ChannelMembership.channel_id).in_(ids),
    )).all())
    counts = dict(session.exec(
        select(ChannelMembership.channel_id, func.count()).where(col(ChannelMembership.channel_id).in_(ids))
        .group_by(col(ChannelMembership.channel_id))
    ).all())
    cids = {c.community_id for c in channels if c.community_id}
    communities = {c.id: c for c in session.exec(
        select(Community).where(col(Community.id).in_(cids))
    ).all()} if cids else {}
    admin_of = set(session.exec(select(CommunityMembership.community_id).where(
        col(CommunityMembership.community_id).in_(cids), CommunityMembership.user_id == viewer.id,
        CommunityMembership.status == "ACTIVE", col(CommunityMembership.role).in_(("OWNER", "MODERATOR")),
    )).all()) if cids else set()
    out = []
    for c in channels:
        community = communities.get(c.community_id) if c.community_id else None
        out.append(ChannelPublic(
            id=c.id, slug=c.slug, name=c.name, description=c.description, category=c.category,
            joined=c.id in joined, member_count=counts.get(c.id, 0),
            community_id=c.community_id, community_name=community.name if community else None,
            can_manage=c.community_id in admin_of, pinned_post_id=c.pinned_post_id,
        ))
    return out


def channel_public(session: SessionDep, viewer: CurrentUser, channel: Channel) -> ChannelPublic:
    return channels_public(session, viewer, [channel])[0]


@router.get("/channels", response_model=list[ChannelPublic])
def list_channels(session: SessionDep, current_user: CurrentUser) -> list[ChannelPublic]:
    channels = session.exec(select(Channel).where(Channel.status == "ACTIVE").order_by(Channel.name)).all()
    return channels_public(session, current_user, list(channels))


@router.post("/channels", response_model=ChannelPublic, status_code=status.HTTP_201_CREATED)
def create_channel(session: SessionDep, current_user: CurrentUser, data: ChannelCreate) -> ChannelPublic:
    """社群频道：只有开了社团版 / 赛事版的群，群主或管理员能开，一个群一个。个人不能建频道。"""
    try:
        community, membership = O.member_of(session, data.community_id, current_user.id)
        O.need_admin(membership)
        O.need_feature(session, community, P.F_CHANNEL)
    except O.OrgError as e:
        raise HTTPException(status_code=e.status_code, detail={"code": e.code, "message": e.message})
    if not data.name:
        raise HTTPException(status_code=400, detail={"code": "CHANNEL_NAME_REQUIRED", "message": "请填写频道名称"})
    if session.exec(select(Channel).where(Channel.community_id == community.id)).first() is not None:
        raise HTTPException(status_code=409, detail={"code": "CHANNEL_EXISTS", "message": "这个群已经开通了社群频道"})
    taken = session.exec(select(Channel).where(Channel.name == data.name, Channel.status == "ACTIVE")).first()
    if taken is not None:
        raise HTTPException(status_code=409, detail={"code": "CHANNEL_NAME_TAKEN", "message": "这个名字已经有频道在用，换一个吧"})
    check_texts(session, [data.name, data.description], kind="channel", user_id=current_user.id)
    channel = Channel(slug=f"org-{community.id.hex[:12]}", name=data.name, description=data.description,
                      category="社群", community_id=community.id, created_by=current_user.id)
    session.add(channel)
    session.add(ChannelMembership(channel_id=channel.id, user_id=current_user.id))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": "CHANNEL_EXISTS", "message": "这个群已经开通了社群频道"})
    session.refresh(channel)
    return channel_public(session, current_user, channel)


def require_channel_admin(session: SessionDep, viewer: CurrentUser, channel_id: uuid.UUID) -> Channel:
    channel = require_active_channel(session, channel_id)
    if channel.community_id is None or not channel_public(session, viewer, channel).can_manage:
        raise HTTPException(status_code=403, detail={"code": "NOT_ADMIN", "message": "只有社群的群主或管理员能管理这个频道"})
    return channel


@router.put("/channels/{channel_id}/pin", response_model=ChannelPublic)
def pin_channel_post(session: SessionDep, current_user: CurrentUser, channel_id: uuid.UUID,
                     data: ChannelPin) -> ChannelPublic:
    """社群频道置顶一条帖子（post_id 为空 = 取消置顶）。"""
    channel = require_channel_admin(session, current_user, channel_id)
    if data.post_id is not None:
        post = require_visible_post(session, current_user, data.post_id)
        if post.channel_id != channel.id:
            raise HTTPException(status_code=400, detail={"code": "POST_NOT_IN_CHANNEL", "message": "只能置顶这个频道里的帖子"})
    channel.pinned_post_id = data.post_id
    session.add(channel)
    session.commit()
    return channel_public(session, current_user, channel)


@router.delete("/channels/{channel_id}/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_channel_post(session: SessionDep, current_user: CurrentUser, channel_id: uuid.UUID,
                        post_id: uuid.UUID) -> Response:
    """社群频道管理员删除频道里的帖子。"""
    channel = require_channel_admin(session, current_user, channel_id)
    post = session.get(Post, post_id)
    if post is None or post.channel_id != channel.id or post.status != "PUBLISHED":
        raise HTTPException(status_code=404, detail={"code": "POST_NOT_FOUND", "message": "帖子不存在或已删除"})
    post.status = "DELETED"
    post.deleted_at = utc_now()
    post.version += 1
    session.add(post)
    if channel.pinned_post_id == post.id:
        channel.pinned_post_id = None
        session.add(channel)
    session.commit()
    return Response(status_code=204)


def channel_member_count(session: SessionDep, channel_id: uuid.UUID) -> int:
    return session.exec(select(func.count()).select_from(ChannelMembership).where(
        ChannelMembership.channel_id == channel_id,
    )).one()


@router.post("/channels/{channel_id}:join", response_model=ChannelPublic)
def join_channel(session: SessionDep, current_user: CurrentUser, channel_id: uuid.UUID) -> ChannelPublic:
    """加入频道。加入官方频道也是告诉 Tiro 你对这个主题感兴趣（发现「综合」会多推一些）。"""
    channel = require_active_channel(session, channel_id)
    existing = session.exec(select(ChannelMembership).where(
        ChannelMembership.channel_id == channel_id,
        ChannelMembership.user_id == current_user.id,
    )).first()
    if existing is None:
        session.add(ChannelMembership(channel_id=channel_id, user_id=current_user.id))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            require_membership(session, channel_id, current_user.id)
    return channel_public(session, current_user, channel)


@router.post("/channels/{channel_id}:leave", response_model=ChannelPublic)
def leave_channel(session: SessionDep, current_user: CurrentUser, channel_id: uuid.UUID) -> ChannelPublic:
    channel = require_active_channel(session, channel_id)
    existing = session.exec(select(ChannelMembership).where(
        ChannelMembership.channel_id == channel_id,
        ChannelMembership.user_id == current_user.id,
    )).first()
    if existing is not None:
        session.delete(existing)
        session.commit()
    return channel_public(session, current_user, channel)


# 发现「综合」按兴趣轻量加权：页内对得上兴趣的帖子往前挪几位（不跨页，分页仍按时间）
INTEREST_LIFT = 6


@router.get("/feed", response_model=list[PostPublic])
def feed(session: SessionDep, current_user: CurrentUser,
         channel_id: uuid.UUID | None = None, cursor: str | None = None,
         limit: int = Query(default=20, ge=1, le=50)) -> list[PostPublic]:
    statement = visible_posts(session, current_user)
    if channel_id is None:
        items, posts = post_page_rows(session, current_user, statement, cursor, limit)
        interests = interest_channel_ids(session, current_user.id)
        if interests and posts:
            ids = [p.id for p in posts]
            liked = set(session.exec(select(PostChannelTag.post_id).where(
                col(PostChannelTag.post_id).in_(ids), col(PostChannelTag.channel_id).in_(interests),
            )).all()) | {p.id for p in posts if p.channel_id in interests}
            if liked:
                order = sorted(range(len(items)),
                               key=lambda i: i - (INTEREST_LIFT + 0.5 if posts[i].id in liked else 0))
                last = items[-1].cursor  # 下一页从这一页最早的一条之后开始
                items = [items[i] for i in order]
                for item in items:
                    item.cursor = last
        return items
    channel = require_active_channel(session, channel_id)
    if channel.community_id is None:
        # 官方频道：发在这里的 + 内容对得上这个主题的
        tagged = select(PostChannelTag.post_id).where(PostChannelTag.channel_id == channel_id)
        statement = statement.where(or_(Post.channel_id == channel_id, col(Post.id).in_(tagged)))
    else:
        statement = statement.where(Post.channel_id == channel_id)
    pinned: list[PostPublic] = []
    if channel.pinned_post_id is not None:
        statement = statement.where(Post.id != channel.pinned_post_id)
        if cursor is None:
            post = session.exec(visible_posts(session, current_user).where(
                Post.id == channel.pinned_post_id, Post.channel_id == channel_id,
            )).first()
            if post is not None:
                pinned = posts_public(session, current_user, [post])
                pinned[0].pinned = True
    items = post_page(session, current_user, statement, cursor, limit)
    if pinned and items:
        pinned[0].cursor = items[-1].cursor
    return pinned + items


def post_page_rows(session: SessionDep, viewer: CurrentUser, statement: SelectOfScalar[Post],
                   cursor: str | None, limit: int) -> tuple[list[PostPublic], list[Post]]:
    if cursor is not None:
        statement = statement.where(tuple_(col(Post.created_at), col(Post.id)) < post_position(session, viewer, cursor))
    posts = list(session.exec(statement.order_by(col(Post.created_at).desc(), col(Post.id).desc()).limit(limit)).all())
    items = posts_public(session, viewer, posts)
    for item, post in zip(items, posts, strict=True):
        item.cursor = encode_cursor(post.created_at, post.id)
    return items, posts


def post_page(session: SessionDep, viewer: CurrentUser, statement: SelectOfScalar[Post],
              cursor: str | None, limit: int) -> list[PostPublic]:
    """Newest first. ``cursor`` is the last item's ``cursor`` from the previous
    page (a post id is still accepted)."""
    return post_page_rows(session, viewer, statement, cursor, limit)[0]


@router.get("/posts/bookmarked", response_model=list[PostPublic])
def bookmarked_posts(session: SessionDep, current_user: CurrentUser,
                     cursor: str | None = None,
                     limit: int = Query(default=20, ge=1, le=50)) -> list[PostPublic]:
    """我收藏的帖子（V9「收藏」），最近收藏的在前。仍按当前可见性过滤：删帖、屏蔽或改了可见范围后不再出现。"""

    statement = visible_posts(session, current_user).join(
        PostBookmark, col(PostBookmark.post_id) == col(Post.id)
    ).where(PostBookmark.user_id == current_user.id)
    if cursor is not None:
        position = decode_cursor(cursor)
        if isinstance(position, uuid.UUID):  # older cursor: the post id
            require_visible_post(session, current_user, position)
            mark = session.exec(select(PostBookmark).where(
                PostBookmark.post_id == position, PostBookmark.user_id == current_user.id,
            )).first()
            if mark is None:
                raise HTTPException(status_code=404, detail={"code": "POST_NOT_FOUND", "message": "帖子不存在或已删除"})
            position = (mark.created_at, mark.id)
        statement = statement.where(tuple_(col(PostBookmark.created_at), col(PostBookmark.id)) < position)
    rows = session.execute(statement.add_columns(col(PostBookmark.created_at), col(PostBookmark.id)).order_by(
        col(PostBookmark.created_at).desc(), col(PostBookmark.id).desc()
    ).limit(limit)).tuples().all()
    items = posts_public(session, current_user, [post for post, _, _ in rows])
    for item, (_, marked_at, mark_id) in zip(items, rows, strict=True):
        item.cursor = encode_cursor(marked_at, mark_id)
    return items


@router.post("/posts", response_model=PostPublic, status_code=status.HTTP_201_CREATED)
def create_post(session: SessionDep, current_user: CurrentUser, data: PostCreate) -> PostPublic:
    existing = session.exec(select(Post).where(
        Post.author_id == current_user.id, Post.client_post_id == data.client_post_id
    )).first()
    if existing is not None:
        if not same_post_request(session, existing, data):
            raise HTTPException(status_code=409, detail={"code": "POST_IDEMPOTENCY_CONFLICT", "message": "Post key reused with different content"})
        return post_public(session, current_user, existing)
    rate_limit("posts", current_user.id, settings.RATE_LIMIT_POSTS_PER_USER)
    if data.channel_id is not None:
        require_active_channel(session, data.channel_id)
        require_membership(session, data.channel_id, current_user.id)
    validate_audience(session, data.audience_user_ids)
    sticker_media = post_sticker_media(session, current_user.id, data.content_json)
    sd = extract_post_supply_demand(data.body, use_llm=True)
    stored_json: dict[str, object] | None = (
        dict(data.content_json) if isinstance(data.content_json, dict) else None
    )
    if sd is not None:
        stored_json = {**(stored_json or {}), "supply_demand": sd}
    post = Post(
        author_id=current_user.id,
        client_post_id=data.client_post_id,
        channel_id=data.channel_id,
        body=data.body,
        visibility=data.visibility,
        ai_declared=data.ai_declared,
        content_json=stored_json,
    )
    session.add(post)
    link_content_stickers(session, sticker_media, post_id=post.id)
    for slug in topics_in(post.body):
        session.add(PostTopic(post_id=post.id, slug=slug))
    tag_post(session, post.id, post.body)
    for member_id in data.audience_user_ids:
        session.add(PostAudience(post_id=post.id, user_id=member_id))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        replay = session.exec(select(Post).where(
            Post.author_id == current_user.id, Post.client_post_id == data.client_post_id,
        )).first()
        if replay is None:
            raise
        if not same_post_request(session, replay, data):
            raise HTTPException(status_code=409, detail={"code": "POST_IDEMPOTENCY_CONFLICT", "message": "Post key reused with different content"})
        return post_public(session, current_user, replay)
    session.refresh(post)
    return post_public(session, current_user, post)


@router.get("/posts/{post_id}", response_model=PostPublic)
def get_post(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID) -> PostPublic:
    return post_public(session, current_user, require_visible_post(session, current_user, post_id))


@router.delete("/posts/{post_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_post(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID,
                if_match: str | None = Header(default=None)) -> Response:
    post = require_visible_post(session, current_user, post_id)
    if post.author_id != current_user.id:
        raise HTTPException(status_code=404, detail={"code": "POST_NOT_FOUND", "message": "Post not found"})
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"})
    if if_match.strip('"') != str(post.version):
        raise HTTPException(status_code=412, detail={"code": "POST_VERSION_MISMATCH", "message": "Post version changed"})
    post.status = "DELETED"
    post.deleted_at = utc_now()
    post.version += 1
    session.add(post)
    session.commit()
    return Response(status_code=204)


@router.get("/posts/{post_id}/comments", response_model=list[CommentPublic])
def list_comments(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID,
                  cursor: uuid.UUID | None = None,
                  limit: int = Query(default=50, ge=1, le=100)) -> list[CommentPublic]:
    require_visible_post(session, current_user, post_id)
    hidden = hidden_author_ids(session, current_user.id)
    # A deleted top-level comment stays as 「该评论已删除」 while it has replies;
    # the same rule gives every comment_count (shown_comment_clauses).
    _, listed = shown_comment_clauses(hidden)
    statement = select(Comment).where(Comment.post_id == post_id, listed)
    if cursor is not None:
        # A deleted comment can still be the last one on a page.
        anchor = session.get(Comment, cursor)
        if (anchor is None or anchor.post_id != post_id or anchor.author_id in hidden
                or anchor.status not in {"PUBLISHED", "DELETED"}):
            raise HTTPException(status_code=404, detail={"code": "COMMENT_NOT_FOUND"})
        statement = statement.where(tuple_(col(Comment.created_at), col(Comment.id)) >
                                    (anchor.created_at, anchor.id))
    comments = session.exec(statement.order_by(col(Comment.created_at), col(Comment.id)).limit(limit)).all()
    return comments_public(session, current_user, list(comments))


@router.post("/posts/{post_id}/comments", response_model=CommentPublic, status_code=status.HTTP_201_CREATED)
def create_comment(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID,
                   data: CommentCreate) -> CommentPublic:
    require_visible_post(session, current_user, post_id)
    existing = session.exec(select(Comment).where(
        Comment.post_id == post_id, Comment.author_id == current_user.id,
        Comment.client_comment_id == data.client_comment_id,
    )).first()
    if existing is not None:
        if (existing.body != data.body or existing.parent_id != data.parent_id or existing.media_id != data.media_id
                or existing.content_json != data.content_json):
            raise HTTPException(status_code=409, detail={"code": "COMMENT_IDEMPOTENCY_CONFLICT", "message": "Comment key reused"})
        return comment_public(session, current_user, existing)
    rate_limit("comments", current_user.id, settings.RATE_LIMIT_COMMENTS_PER_USER)
    if data.parent_id is not None:
        parent = session.get(Comment, data.parent_id)
        if (parent is None or parent.post_id != post_id or parent.status != "PUBLISHED"
                or parent.author_id in hidden_author_ids(session, current_user.id)):
            raise HTTPException(status_code=404, detail={"code": "COMMENT_NOT_FOUND", "message": "Comment not found"})
        if parent.parent_id is not None:
            raise HTTPException(status_code=400, detail={"code": "COMMENT_DEPTH_EXCEEDED", "message": "Only one reply level is supported"})
    if data.media_id is not None:
        media = session.get(MediaObject, data.media_id)
        if (media is None or media.owner_id != current_user.id or media.purpose != "COMMENT_IMAGE"
                or media.status != "READY"
                or session.exec(select(Comment.id).where(Comment.media_id == data.media_id)).first() is not None):
            raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not available"})
    sticker_media = comment_sticker_media(session, current_user.id, data.body, data.content_json)
    comment = Comment(post_id=post_id, author_id=current_user.id,
                      client_comment_id=data.client_comment_id, parent_id=data.parent_id,
                      body=data.body, media_id=data.media_id, content_json=data.content_json)
    session.add(comment)
    link_content_stickers(session, [sticker_media] if sticker_media else [], comment_id=comment.id)
    session.add(OutboxEvent(
        aggregate_type="content_comment", aggregate_id=comment.id,
        event_type="post.replied" if data.parent_id else "post.commented",
        payload={"post_id": str(post_id)},
    ))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        replay = session.exec(select(Comment).where(
            Comment.post_id == post_id, Comment.author_id == current_user.id,
            Comment.client_comment_id == data.client_comment_id,
        )).first()
        if replay is None:
            raise
        if (replay.body != data.body or replay.parent_id != data.parent_id or replay.media_id != data.media_id
                or replay.content_json != data.content_json):
            raise HTTPException(status_code=409, detail={"code": "COMMENT_IDEMPOTENCY_CONFLICT", "message": "Comment key reused"})
        return comment_public(session, current_user, replay)
    session.refresh(comment)
    return comment_public(session, current_user, comment)


@router.delete("/comments/{comment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_comment(session: SessionDep, current_user: CurrentUser, comment_id: uuid.UUID) -> Response:
    """The comment's author or the post's author removes it. Its replies stay;
    while it has any it is listed as 「该评论已删除」, otherwise it disappears.
    comment_count drops by one either way."""
    comment = session.get(Comment, comment_id)
    if comment is not None and comment.status == "DELETED" and comment.author_id == current_user.id:
        return Response(status_code=204)
    comment = visible_comment(session, current_user, comment_id)
    post = session.get(Post, comment.post_id)
    if current_user.id not in {comment.author_id, post.author_id if post else None}:
        raise HTTPException(status_code=403, detail={"code": "COMMENT_DELETE_FORBIDDEN",
                                                     "message": "只有评论作者和帖子作者可以删除评论"})
    comment.status = "DELETED"
    comment.deleted_at = utc_now()
    session.add(comment)
    session.commit()
    return Response(status_code=204)


def visible_comment(session: SessionDep, viewer: CurrentUser, comment_id: uuid.UUID) -> Comment:
    comment = session.get(Comment, comment_id)
    if comment is None or comment.status != "PUBLISHED":
        raise HTTPException(status_code=404, detail={"code": "COMMENT_NOT_FOUND"})
    require_visible_post(session, viewer, comment.post_id)
    if comment.author_id in hidden_author_ids(session, viewer.id):
        raise HTTPException(status_code=404, detail={"code": "COMMENT_NOT_FOUND"})
    return comment


@router.post("/comments/{comment_id}:like", status_code=status.HTTP_204_NO_CONTENT)
def like_comment(session: SessionDep, current_user: CurrentUser, comment_id: uuid.UUID) -> Response:
    visible_comment(session, current_user, comment_id)
    existing = session.exec(select(CommentReaction.id).where(
        CommentReaction.comment_id == comment_id, CommentReaction.user_id == current_user.id,
    )).first()
    if existing is None:
        session.add(CommentReaction(comment_id=comment_id, user_id=current_user.id))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            if session.exec(select(CommentReaction.id).where(
                CommentReaction.comment_id == comment_id, CommentReaction.user_id == current_user.id,
            )).first() is None:
                raise
    return Response(status_code=204)


@router.post("/comments/{comment_id}:unlike", status_code=status.HTTP_204_NO_CONTENT)
def unlike_comment(session: SessionDep, current_user: CurrentUser, comment_id: uuid.UUID) -> Response:
    visible_comment(session, current_user, comment_id)
    existing = session.exec(select(CommentReaction).where(
        CommentReaction.comment_id == comment_id, CommentReaction.user_id == current_user.id,
    )).first()
    if existing is not None:
        session.delete(existing)
        session.commit()
    return Response(status_code=204)


@router.post("/posts/{post_id}:like", status_code=status.HTTP_204_NO_CONTENT)
def like_post(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID) -> Response:
    require_visible_post(session, current_user, post_id)
    existing = session.exec(select(PostReaction).where(
        PostReaction.post_id == post_id, PostReaction.user_id == current_user.id,
    )).first()
    if existing is None:
        session.add(PostReaction(post_id=post_id, user_id=current_user.id))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            if session.exec(select(PostReaction.id).where(
                PostReaction.post_id == post_id, PostReaction.user_id == current_user.id,
            )).first() is None:
                raise
    return Response(status_code=204)


@router.post("/posts/{post_id}:unlike", status_code=status.HTTP_204_NO_CONTENT)
def unlike_post(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID) -> Response:
    require_visible_post(session, current_user, post_id)
    existing = session.exec(select(PostReaction).where(
        PostReaction.post_id == post_id, PostReaction.user_id == current_user.id,
    )).first()
    if existing is not None:
        session.delete(existing)
        session.commit()
    return Response(status_code=204)


def require_profile_for_content(session: SessionDep, viewer: CurrentUser, handle: str) -> PublicProfile:
    """The page's owner always reaches their own page, PRIVATE or not."""
    profile = session.exec(select(PublicProfile).where(PublicProfile.handle == handle.lower())).first()
    if profile is not None and profile.user_id == viewer.id:
        return profile
    if profile is None or profile.visibility != "PUBLIC" or profile.user_id in hidden_author_ids(session, viewer.id):
        raise HTTPException(status_code=404, detail={"code": "PUBLIC_PROFILE_NOT_FOUND", "message": "Public profile not found"})
    return profile


@router.get("/profiles/{handle}/posts", response_model=list[PostPublic])
def profile_posts(session: SessionDep, current_user: CurrentUser, handle: str,
                  cursor: str | None = None,
                  limit: int = Query(default=20, ge=1, le=50)) -> list[PostPublic]:
    profile = require_profile_for_content(session, current_user, handle)
    statement = visible_posts(session, current_user).where(Post.author_id == profile.user_id)
    return post_page(session, current_user, statement, cursor, limit)


@router.get("/profiles/{handle}/replies", response_model=list[CommentPublic])
def profile_replies(session: SessionDep, current_user: CurrentUser, handle: str,
                    limit: int = Query(default=20, ge=1, le=50)) -> list[CommentPublic]:
    profile = require_profile_for_content(session, current_user, handle)
    if not profile.reply_history_visible and profile.user_id != current_user.id:
        raise HTTPException(status_code=404, detail={"code": "REPLY_HISTORY_PRIVATE", "message": "Reply history is private"})
    visible_ids = visible_posts(session, current_user).with_only_columns(col(Post.id)).subquery()
    comments = session.exec(select(Comment).where(
        Comment.author_id == profile.user_id, Comment.status == "PUBLISHED",
        col(Comment.post_id).in_(select(visible_ids.c.id)),
    ).order_by(col(Comment.created_at).desc(), col(Comment.id).desc()).limit(limit)).all()
    return [comment_public(session, current_user, comment) for comment in comments]


@router.get("/topics/{slug}/posts", response_model=list[PostPublic])
def topic_posts(session: SessionDep, current_user: CurrentUser, slug: str,
                cursor: str | None = None,
                limit: int = Query(default=20, ge=1, le=50)) -> list[PostPublic]:
    topic = slug.casefold()
    if not topic or len(topic) > 40:
        raise HTTPException(status_code=400, detail={"code": "TOPIC_INVALID", "message": "Invalid topic"})
    topic_ids = select(PostTopic.post_id).where(PostTopic.slug == topic)
    statement = visible_posts(session, current_user).where(col(Post.id).in_(topic_ids))
    return post_page(session, current_user, statement, cursor, limit)


@router.post("/posts/{post_id}:bookmark", status_code=status.HTTP_204_NO_CONTENT)
def bookmark_post(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID) -> Response:
    require_visible_post(session, current_user, post_id)
    existing = session.exec(select(PostBookmark).where(
        PostBookmark.post_id == post_id, PostBookmark.user_id == current_user.id,
    )).first()
    if existing is None:
        session.add(PostBookmark(post_id=post_id, user_id=current_user.id))
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            if session.exec(select(PostBookmark.id).where(
                PostBookmark.post_id == post_id, PostBookmark.user_id == current_user.id,
            )).first() is None:
                raise
    return Response(status_code=204)


@router.post("/posts/{post_id}:unbookmark", status_code=status.HTTP_204_NO_CONTENT)
def unbookmark_post(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID) -> Response:
    require_visible_post(session, current_user, post_id)
    existing = session.exec(select(PostBookmark).where(
        PostBookmark.post_id == post_id, PostBookmark.user_id == current_user.id,
    )).first()
    if existing is not None:
        session.delete(existing)
        session.commit()
    return Response(status_code=204)
