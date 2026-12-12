"""发现 › 关注: posts from people I follow (newest first) and 推荐关注 for the empty state.

Posts go through the same ``visible_posts`` filter as every other list (visibility, audiences, blocks both
ways), so following someone never shows more than their page would. The page is built by ``posts_public``
(content.py), a fixed number of queries whatever its length.
"""

import uuid
from collections import Counter

from fastapi import APIRouter, Query
from sqlalchemy import func, tuple_
from sqlmodel import SQLModel, col, select

from app.api.deps import CurrentUser, SessionDep
from app.api.routes.content import posts_public
from app.content.models import Follow, Post
from app.content.profiles import PublicProfile, PublicProfileTag
from app.content.schemas import PostPublic
from app.content.service import (
    encode_cursor,
    hidden_author_ids,
    names_for,
    post_position,
    visible_posts,
)
from app.models import User

router = APIRouter(prefix="/feed", tags=["content"])


@router.get("/following", response_model=list[PostPublic])
def following_feed(
    session: SessionDep,
    current_user: CurrentUser,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=50),
) -> list[PostPublic]:
    """关注: posts of the people I follow, newest first; pass the last item's ``cursor`` for the next page."""
    followees = (
        select(Follow.followee_id)
        .join(User, col(User.id) == col(Follow.followee_id))
        .where(
            Follow.follower_id == current_user.id,
            col(User.is_active).is_(True),
        )
    )
    statement = visible_posts(session, current_user).where(
        col(Post.author_id).in_(followees)
    )
    if cursor is not None:
        statement = statement.where(
            tuple_(col(Post.created_at), col(Post.id))
            < post_position(session, current_user, cursor)
        )
    posts = list(
        session.exec(
            statement.order_by(col(Post.created_at).desc(), col(Post.id).desc()).limit(
                limit
            )
        ).all()
    )
    items = posts_public(session, current_user, posts)
    for item, post in zip(items, posts, strict=True):
        item.cursor = encode_cursor(post.created_at, post.id)
    return items


class FollowSuggestion(SQLModel):
    user_id: uuid.UUID
    handle: str
    display_name: str
    avatar_media_id: uuid.UUID | None = None
    headline: str | None = None
    institution: str | None = None
    # 同校 / 共同标签「xx」 / 「n 人关注」; empty when none applies
    reason: str


@router.get("/following/suggestions", response_model=list[FollowSuggestion])
def follow_suggestions(
    session: SessionDep,
    current_user: CurrentUser,
    limit: int = Query(default=6, ge=1, le=20),
) -> list[FollowSuggestion]:
    """推荐关注: public pages that allow recommendation, not me, not blocked either way, not followed yet.
    Same school first, then shared tags, then the most followed."""
    me = current_user.id
    hidden = hidden_author_ids(session, me)
    followed = select(Follow.followee_id).where(Follow.follower_id == me)
    base = (
        select(PublicProfile)
        .join(User, col(User.id) == col(PublicProfile.user_id))
        .where(
            PublicProfile.visibility == "PUBLIC",
            col(PublicProfile.recommend_visible).is_(True),
            col(User.tiros_recommendable).is_(True),
            col(User.is_active).is_(True),
            PublicProfile.user_id != me,
            col(PublicProfile.user_id).not_in(followed),
        )
    )
    if hidden:
        base = base.where(col(PublicProfile.user_id).not_in(hidden))
    mine = session.exec(
        select(PublicProfile).where(PublicProfile.user_id == me)
    ).first()
    school = (mine.institution or "").strip().casefold() if mine else ""
    my_tags = dict(
        session.exec(
            select(PublicProfileTag.normalized_tag, PublicProfileTag.text).where(
                PublicProfileTag.user_id == me
            )
        ).all()
    )
    pool: dict[uuid.UUID, PublicProfile] = {}
    if school:
        for row in session.exec(
            base.where(
                func.lower(func.trim(col(PublicProfile.institution))) == school
            ).limit(50)
        ).all():
            pool[row.user_id] = row
    shared: dict[uuid.UUID, list[str]] = {}
    if my_tags:
        tagged = (
            base.join(
                PublicProfileTag,
                col(PublicProfileTag.user_id) == col(PublicProfile.user_id),
            )
            .where(col(PublicProfileTag.normalized_tag).in_(list(my_tags)))
            .add_columns(col(PublicProfileTag.normalized_tag))
            .limit(200)
        )
        for row, tag in session.execute(tagged).tuples().all():
            pool[row.user_id] = row
            shared.setdefault(row.user_id, []).append(my_tags[tag])
    popular = (
        base.add_columns(func.count(col(Follow.id)).label("n"))
        .outerjoin(Follow, col(Follow.followee_id) == col(PublicProfile.user_id))
        .group_by(col(PublicProfile.id))
        .order_by(
            func.count(col(Follow.id)).desc(), col(PublicProfile.created_at).desc()
        )
    )
    for row, _ in session.execute(popular.limit(30)).tuples().all():
        pool.setdefault(row.user_id, row)
    if not pool:
        return []
    fans = Counter(
        dict(
            session.exec(
                select(Follow.followee_id, func.count())
                .where(col(Follow.followee_id).in_(list(pool)))
                .group_by(col(Follow.followee_id))
            ).all()
        )
    )

    def same_school(row: PublicProfile) -> bool:
        return bool(school) and (row.institution or "").strip().casefold() == school

    ranked = sorted(
        pool.values(),
        key=lambda row: (
            not same_school(row),
            -len(shared.get(row.user_id, [])),
            -fans[row.user_id],
            row.handle,
        ),
    )[:limit]
    named = names_for(session, me, [row.user_id for row in ranked])
    result = []
    for row in ranked:
        if same_school(row):
            reason = "同校"
        elif shared.get(row.user_id):
            reason = f"共同标签「{shared[row.user_id][0]}」"
        elif fans[row.user_id]:
            reason = f"{fans[row.user_id]} 人关注"
        else:
            reason = ""
        result.append(
            FollowSuggestion(
                user_id=row.user_id,
                handle=row.handle,
                display_name=named[row.user_id][0],
                avatar_media_id=row.avatar_media_id,
                headline=row.headline or None,
                institution=row.institution or None,
                reason=reason,
            )
        )
    return result
