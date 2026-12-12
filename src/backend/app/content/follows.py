"""Follow graph (关注 / 关注者 / 互关) shared by the follow API and post visibility."""

import uuid

from sqlalchemy import and_, delete, func, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.agent.models import OutboxEvent, UserBlock
from app.content.models import Follow


def is_blocked(session: Session, left: uuid.UUID, right: uuid.UUID) -> bool:
    return (
        session.exec(
            select(UserBlock.id).where(
                or_(
                    and_(
                        col(UserBlock.blocker_id) == left,
                        col(UserBlock.blocked_id) == right,
                    ),
                    and_(
                        col(UserBlock.blocker_id) == right,
                        col(UserBlock.blocked_id) == left,
                    ),
                )
            )
        ).first()
        is not None
    )


def follow_exists(
    session: Session, follower_id: uuid.UUID, followee_id: uuid.UUID
) -> bool:
    return (
        session.exec(
            select(Follow.id).where(
                Follow.follower_id == follower_id,
                Follow.followee_id == followee_id,
            )
        ).first()
        is not None
    )


def is_mutual(session: Session, left: uuid.UUID, right: uuid.UUID) -> bool:
    return follow_exists(session, left, right) and follow_exists(session, right, left)


def follow_user(
    session: Session, follower_id: uuid.UUID, followee_id: uuid.UUID
) -> bool:
    """Create the follow if missing. Returns True when a new follow row was created.

    The caller validates self-follow, target existence and blocks first.
    """
    if follow_exists(session, follower_id, followee_id):
        return False
    follow = Follow(follower_id=follower_id, followee_id=followee_id)
    session.add(follow)
    session.flush()
    session.add(
        OutboxEvent(
            aggregate_type="user_follow",
            aggregate_id=follow.id,
            event_type="user.followed",
            payload={"follower_id": str(follower_id), "followee_id": str(followee_id)},
        )
    )
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        if follow_exists(session, follower_id, followee_id):
            return False
        raise
    return True


def unfollow_user(
    session: Session, follower_id: uuid.UUID, followee_id: uuid.UUID
) -> None:
    session.execute(
        delete(Follow).where(
            col(Follow.follower_id) == follower_id,
            col(Follow.followee_id) == followee_id,
        )
    )
    session.commit()


def remove_follows_between(session: Session, left: uuid.UUID, right: uuid.UUID) -> None:
    """Drop follows in both directions (used when one user blocks the other). Does not commit."""
    session.execute(
        delete(Follow).where(
            or_(
                and_(col(Follow.follower_id) == left, col(Follow.followee_id) == right),
                and_(col(Follow.follower_id) == right, col(Follow.followee_id) == left),
            )
        )
    )


def ensure_mutual_follows(session: Session, left: uuid.UUID, right: uuid.UUID) -> None:
    """互相关注 = 好友: make the two follow each other (missing rows only, no
    「X 关注了你」 notice: they already agreed, e.g. by accepting a 协作邀请 or
    an old 联系人申请). Blocked pairs are left alone. Does not commit."""
    if left == right or is_blocked(session, left, right):
        return
    for follower, followee in ((left, right), (right, left)):
        if not follow_exists(session, follower, followee):
            session.add(Follow(follower_id=follower, followee_id=followee))
    session.flush()


def mutual_count(session: Session, user_id: uuid.UUID) -> int:
    back = Follow.__table__.alias("back")
    return session.exec(
        select(func.count())
        .select_from(Follow)
        .join(back, and_(back.c.follower_id == Follow.followee_id, back.c.followee_id == Follow.follower_id))
        .where(Follow.follower_id == user_id)
    ).one()


def follow_counts(session: Session, user_id: uuid.UUID) -> tuple[int, int]:
    following = session.exec(
        select(func.count()).select_from(Follow).where(Follow.follower_id == user_id)
    ).one()
    followers = session.exec(
        select(func.count()).select_from(Follow).where(Follow.followee_id == user_id)
    ).one()
    return following, followers
