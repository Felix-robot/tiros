import uuid

from sqlmodel import Session, col, select

from app.community.models import Community, CommunityMembership
from app.models import User


def can_recommend_user(session: Session, user_id: uuid.UUID) -> bool:
    user = session.get(User, user_id)
    return bool(user and user.is_active and user.tiros_recommendable)


def shares_active_community(session: Session, left: uuid.UUID, right: uuid.UUID) -> bool:
    community_ids = session.exec(select(CommunityMembership.community_id).join(
        Community, col(Community.id) == col(CommunityMembership.community_id)
    ).where(CommunityMembership.user_id == left,
            CommunityMembership.status == "ACTIVE", Community.status == "ACTIVE")).all()
    if not community_ids:
        return False
    return session.exec(select(CommunityMembership.id).where(
        CommunityMembership.user_id == right,
        CommunityMembership.status == "ACTIVE",
        col(CommunityMembership.community_id).in_(community_ids),
    )).first() is not None


def can_invite_user(session: Session, requester_id: uuid.UUID, recipient_id: uuid.UUID) -> bool:
    user = session.get(User, recipient_id)
    if user is None or not user.is_active:
        return False
    if user.invitation_scope == "ANYONE":
        return True
    if user.invitation_scope == "SHARED_COMMUNITIES":
        return shares_active_community(session, requester_id, recipient_id)
    return False
