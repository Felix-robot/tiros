import uuid
from datetime import UTC, datetime

from sqlmodel import Session, select

from app.community.models import Community, CommunityMembership


def membership_for(
    session: Session, community_id: uuid.UUID, user_id: uuid.UUID
) -> CommunityMembership | None:
    return session.exec(
        select(CommunityMembership).where(
            CommunityMembership.community_id == community_id,
            CommunityMembership.user_id == user_id,
        )
    ).first()


def active_membership_for(
    session: Session, community_id: uuid.UUID, user_id: uuid.UUID
) -> CommunityMembership | None:
    return session.exec(
        select(CommunityMembership).where(
            CommunityMembership.community_id == community_id,
            CommunityMembership.user_id == user_id,
            CommunityMembership.status == "ACTIVE",
        )
    ).first()


def can_manage_community(
    session: Session, community: Community, user_id: uuid.UUID
) -> bool:
    membership = active_membership_for(session, community.id, user_id)
    return bool(membership and membership.role in {"OWNER", "MODERATOR"})


def can_manage_roles(
    session: Session, community: Community, user_id: uuid.UUID
) -> bool:
    membership = active_membership_for(session, community.id, user_id)
    return bool(membership and membership.role == "OWNER")


def can_read_history(community: Community, membership: CommunityMembership,
                     created_at: datetime) -> bool:
    if community.history_visible_to_new_members:
        return True
    if membership.joined_at is None:
        return False
    joined = membership.joined_at.replace(tzinfo=UTC) if membership.joined_at.tzinfo is None else membership.joined_at
    created = created_at.replace(tzinfo=UTC) if created_at.tzinfo is None else created_at
    return created >= joined
