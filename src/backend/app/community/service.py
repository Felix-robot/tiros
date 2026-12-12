import hashlib
import re
import secrets
import uuid
from datetime import UTC, datetime
from typing import NoReturn

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from app.agent.models import Offer, OutboxEvent
from app.community.models import (
    Community,
    CommunityInvite,
    CommunityInviteRedemption,
    CommunityJoinRequest,
    CommunityMemberSetting,
    CommunityMembership,
    utc_now,
)
from app.community.policy import (
    active_membership_for,
    can_manage_community,
    can_manage_roles,
    membership_for,
)
from app.community.schemas import (
    CommunityCreate,
    CommunityInviteCreate,
    CommunityMemberSettingUpdate,
    CommunityUpdate,
)
from app.core.config import settings
from app.models import User


class CommunityError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _fail(code: str, message: str, status_code: int = 400) -> NoReturn:
    raise CommunityError(code, message, status_code)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value


def _generated_slug(name: str) -> str:
    ascii_slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    base = ascii_slug[:48].strip("-") or "community"
    return f"{base}-{secrets.token_hex(4)}"


def _check_join_policy(join_policy: str | None) -> None:
    """产品设计 4.3：输对邀请码即可入群，本期不做入群审核。"""

    if join_policy == "REQUEST_APPROVAL" and not settings.COMMUNITY_JOIN_APPROVAL_ENABLED:
        _fail("JOIN_APPROVAL_DISABLED", "本期入群不需要审核，输对邀请码即可加入", 422)


def create_community(
    session: Session, *, owner_id: uuid.UUID, data: CommunityCreate
) -> Community:
    _check_join_policy(data.join_policy)
    slug = data.slug or _generated_slug(data.name)
    if session.exec(select(Community).where(Community.slug == slug)).first():
        _fail("COMMUNITY_SLUG_TAKEN", "Community slug is already in use", 409)
    community = Community(
        slug=slug,
        name=data.name.strip(),
        kind=data.kind,
        description=data.description,
        owner_id=owner_id,
        join_policy=data.join_policy,
        max_members=settings.COMMUNITY_DEFAULT_MAX_MEMBERS,
        invite_policy=data.invite_policy or ("ALL" if data.kind == "GROUP" else "ADMINS"),
        history_visible_to_new_members=data.history_visible_to_new_members,
        allow_tiros=data.allow_tiros,
    )
    session.add(community)
    session.flush()
    membership = CommunityMembership(
        community_id=community.id,
        user_id=owner_id,
        role="OWNER",
        status="ACTIVE",
    )
    session.add(membership)
    # Tiros: a community *is* its group chat, so the default room exists from
    # the start and new members land in it after joining.
    from app.community.invite_codes import ensure_default_room

    session.flush()
    ensure_default_room(session, community)
    session.add(
        OutboxEvent(
            aggregate_type="community",
            aggregate_id=community.id,
            event_type="community.created",
            payload={"community_id": str(community.id), "owner_id": str(owner_id)},
        )
    )
    session.commit()
    session.refresh(community)
    return community


def update_community(
    session: Session, *, community_id: uuid.UUID, actor_id: uuid.UUID,
    version: int, data: CommunityUpdate,
) -> Community:
    community = community_for_member(
        session, community_id=community_id, user_id=actor_id
    )
    if not can_manage_community(session, community, actor_id):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    statement = select(Community).where(Community.id == community_id)
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update().execution_options(populate_existing=True)
    community = session.exec(statement).one()
    if community.version != version:
        _fail("COMMUNITY_VERSION_MISMATCH", "Community version changed", 412)
    changes = data.model_dump(exclude_unset=True)
    if "name" in changes:
        name = changes["name"]
        if name is None or not name.strip():
            _fail("COMMUNITY_NAME_INVALID", "Community name is required")
        community.name = name.strip()
    if "description" in changes:
        community.description = changes["description"]
    if "kind" in changes:
        if changes["kind"] is None:
            _fail("COMMUNITY_KIND_INVALID", "Community kind is required")
        community.kind = changes["kind"]
    if "join_policy" in changes:
        if changes["join_policy"] is None:
            _fail("COMMUNITY_JOIN_POLICY_INVALID", "Join policy is required")
        if changes["join_policy"] != community.join_policy:
            _check_join_policy(changes["join_policy"])
        community.join_policy = changes["join_policy"]
    if "invite_policy" in changes:
        if changes["invite_policy"] is None:
            _fail("COMMUNITY_INVITE_POLICY_INVALID", "Invite policy is required")
        community.invite_policy = changes["invite_policy"]
    if "history_visible_to_new_members" in changes:
        if changes["history_visible_to_new_members"] is None:
            _fail("COMMUNITY_HISTORY_POLICY_INVALID", "History policy is required")
        community.history_visible_to_new_members = changes["history_visible_to_new_members"]
    if "allow_tiros" in changes:
        if changes["allow_tiros"] is None:
            _fail("COMMUNITY_TIROS_POLICY_INVALID", "Tiros policy is required")
        community.allow_tiros = changes["allow_tiros"]
    if changes:
        community.version += 1
        community.updated_at = utc_now()
        session.add(community)
        session.add(OutboxEvent(
            aggregate_type="community", aggregate_id=community.id,
            event_type="community.updated",
            payload={"community_id": str(community.id), "version": community.version},
        ))
        session.commit()
        session.refresh(community)
    return community


def community_for_member(
    session: Session, *, community_id: uuid.UUID, user_id: uuid.UUID
) -> Community:
    community = session.get(Community, community_id)
    if (
        not community
        or not active_membership_for(session, community_id, user_id)
    ):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    return community


def get_member_setting(
    session: Session, *, community_id: uuid.UUID, user_id: uuid.UUID
) -> CommunityMemberSetting | None:
    community_for_member(session, community_id=community_id, user_id=user_id)
    return session.exec(select(CommunityMemberSetting).where(
        CommunityMemberSetting.community_id == community_id,
        CommunityMemberSetting.user_id == user_id,
    )).first()


def update_member_setting(
    session: Session, *, community_id: uuid.UUID, user_id: uuid.UUID,
    version: int, data: CommunityMemberSettingUpdate,
) -> CommunityMemberSetting:
    community_for_member(session, community_id=community_id, user_id=user_id)
    statement = select(CommunityMemberSetting).where(
        CommunityMemberSetting.community_id == community_id,
        CommunityMemberSetting.user_id == user_id,
    )
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update().execution_options(populate_existing=True)
    setting = session.exec(statement).first()
    if version != (setting.version if setting else 0):
        _fail("COMMUNITY_SETTING_VERSION_MISMATCH", "Community setting version changed", 412)
    changes = data.model_dump(exclude_unset=True)
    if not changes:
        _fail("COMMUNITY_SETTING_EMPTY", "No settings to change")
    if setting is None:
        setting = CommunityMemberSetting(community_id=community_id, user_id=user_id)
    for field in ("alias", "nickname"):
        if field in changes:
            setattr(setting, field, (changes[field] or "").strip())
    for field in ("pinned", "mute_mode", "hidden"):
        if field in changes:
            if changes[field] is None:
                _fail("COMMUNITY_SETTING_INVALID", "Setting cannot be null")
            setattr(setting, field, changes[field])
    if setting.id is not None and version > 0:
        setting.version += 1
    setting.updated_at = utc_now()
    session.add(setting)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        _fail("COMMUNITY_SETTING_VERSION_MISMATCH", "Community setting version changed", 412)
    session.refresh(setting)
    return setting


def list_communities(
    session: Session, *, user_id: uuid.UUID, include_archived: bool = False
) -> list[Community]:
    statement = (
        select(Community)
        .join(
            CommunityMembership,
            col(CommunityMembership.community_id) == Community.id,
        )
        .where(
            CommunityMembership.user_id == user_id,
            CommunityMembership.status == "ACTIVE",
        )
    )
    if not include_archived:
        # Archived groups' rooms answer 404, so they are not listed by default.
        statement = statement.where(Community.status != "ARCHIVED")
    return list(
        session.exec(
            statement.order_by(col(Community.created_at).desc(), col(Community.id))
        ).all()
    )


def member_count(session: Session, community_id: uuid.UUID) -> int:
    return int(
        session.exec(
            select(func.count())
            .select_from(CommunityMembership)
            .where(
                CommunityMembership.community_id == community_id,
                CommunityMembership.status == "ACTIVE",
            )
        ).one()
    )


def member_counts(session: Session, community_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """member_count for many communities in one query (missing = 0)."""
    if not community_ids:
        return {}
    rows = session.exec(
        select(CommunityMembership.community_id, func.count())
        .where(col(CommunityMembership.community_id).in_(community_ids),
               CommunityMembership.status == "ACTIVE")
        .group_by(col(CommunityMembership.community_id))
    ).all()
    return {community_id: int(count) for community_id, count in rows}


def create_invite(
    session: Session,
    *,
    community_id: uuid.UUID,
    actor_id: uuid.UUID,
    data: CommunityInviteCreate,
) -> tuple[CommunityInvite, str]:
    community = community_for_member(
        session, community_id=community_id, user_id=actor_id
    )
    membership = active_membership_for(session, community_id, actor_id)
    if community.status != "ACTIVE" or membership is None or (
        membership.role not in {"OWNER", "MODERATOR"} and community.invite_policy != "ALL"
    ):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    if not settings.LEGACY_INVITE_TOKENS_ENABLED:
        _fail(
            "LEGACY_INVITE_DISABLED",
            "Long invite links are retired; use the community invite code",
            410,
        )
    expires_at = data.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= utc_now():
        _fail("INVITE_EXPIRY_INVALID", "Invite expiry must be in the future")
    token = secrets.token_urlsafe(32)
    invite = CommunityInvite(
        community_id=community.id,
        created_by=actor_id,
        source=data.source,
        token_hash=token_hash(token),
        max_uses=data.max_uses,
        expires_at=expires_at,
        allowed_email_domains=data.allowed_email_domains,
    )
    session.add(invite)
    session.flush()
    session.add(
        OutboxEvent(
            aggregate_type="community_invite",
            aggregate_id=invite.id,
            event_type="community.invite.created",
            payload={
                "community_id": str(community.id),
                "invite_id": str(invite.id),
            },
        )
    )
    session.commit()
    session.refresh(invite)
    return invite, token


def _available_invite(session: Session, raw_token: str) -> CommunityInvite:
    invite = session.exec(
        select(CommunityInvite).where(
            CommunityInvite.token_hash == token_hash(raw_token)
        )
    ).first()
    if (
        not settings.LEGACY_INVITE_TOKENS_ENABLED
        or not invite
        or invite.code is not None
        or invite.status != "ACTIVE"
        or _aware(invite.expires_at) <= utc_now()
        or invite.used_count >= invite.max_uses
    ):
        _fail("INVITE_NOT_FOUND", "Invite is unavailable", 404)
    community = session.get(Community, invite.community_id)
    if not community or community.status != "ACTIVE":
        _fail("INVITE_NOT_FOUND", "Invite is unavailable", 404)
    return invite


def preview_invite(
    session: Session, raw_token: str
) -> tuple[CommunityInvite, Community]:
    invite = _available_invite(session, raw_token)
    community = session.get(Community, invite.community_id)
    if not community:
        _fail("INVITE_NOT_FOUND", "Invite is unavailable", 404)
    return invite, community


def request_join(
    session: Session, *, raw_token: str, user: User
) -> CommunityJoinRequest:
    invite = _available_invite(session, raw_token)
    community = session.get(Community, invite.community_id)
    assert community is not None
    if community.join_policy != "REQUEST_APPROVAL":
        _fail("JOIN_REQUEST_NOT_REQUIRED", "This invite joins directly", 409)
    if invite.allowed_email_domains:
        domain = str(user.email).rsplit("@", 1)[-1].lower()
        if domain not in set(invite.allowed_email_domains):
            _fail("INVITE_EMAIL_DOMAIN_FORBIDDEN", "This account is not eligible for the invite", 403)
    membership = membership_for(session, community.id, user.id)
    if membership and membership.status in {"ACTIVE", "BANNED"}:
        _fail("JOIN_REQUEST_NOT_ALLOWED", "Membership is not eligible", 409)
    pending = session.exec(select(CommunityJoinRequest).where(
        CommunityJoinRequest.community_id == community.id,
        CommunityJoinRequest.user_id == user.id,
    )).first()
    if pending and pending.status == "PENDING":
        return pending
    if pending:
        pending.invite_id = invite.id
        pending.status = "PENDING"
        pending.decided_by = None
        pending.version += 1
        pending.updated_at = utc_now()
        request = pending
    else:
        request = CommunityJoinRequest(
            community_id=community.id, invite_id=invite.id, user_id=user.id
        )
    session.add(request)
    session.flush()
    session.add(OutboxEvent(
        aggregate_type="community_join_request", aggregate_id=request.id,
        event_type="community.join_requested",
        payload={"community_id": str(community.id), "user_id": str(user.id)},
    ))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        _fail("JOIN_REQUEST_CONFLICT", "Join request conflicted", 409)
    session.refresh(request)
    return request


def list_join_requests(
    session: Session, *, community_id: uuid.UUID, actor_id: uuid.UUID
) -> list[CommunityJoinRequest]:
    community = community_for_member(session, community_id=community_id, user_id=actor_id)
    if not can_manage_community(session, community, actor_id):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    return list(session.exec(select(CommunityJoinRequest).where(
        CommunityJoinRequest.community_id == community_id,
        CommunityJoinRequest.status == "PENDING",
    ).order_by(col(CommunityJoinRequest.created_at))).all())


def decide_join_request(
    session: Session, *, request_id: uuid.UUID, actor_id: uuid.UUID,
    version: int, approve: bool,
) -> CommunityJoinRequest:
    statement = select(CommunityJoinRequest).where(CommunityJoinRequest.id == request_id)
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update().execution_options(populate_existing=True)
    request = session.exec(statement).first()
    if request is None:
        _fail("JOIN_REQUEST_NOT_FOUND", "Join request not found", 404)
    community = community_for_member(session, community_id=request.community_id, user_id=actor_id)
    if not can_manage_community(session, community, actor_id):
        _fail("JOIN_REQUEST_NOT_FOUND", "Join request not found", 404)
    if request.version != version or request.status != "PENDING":
        _fail("JOIN_REQUEST_VERSION_MISMATCH", "Join request has changed", 412)
    if approve:
        invite_statement = select(CommunityInvite).where(CommunityInvite.id == request.invite_id)
        if session.get_bind().dialect.name != "sqlite":
            invite_statement = invite_statement.with_for_update().execution_options(populate_existing=True)
        invite = session.exec(invite_statement).first()
        if (invite is None or invite.status != "ACTIVE"
                or _aware(invite.expires_at) <= utc_now()
                or invite.used_count >= invite.max_uses
                or community.status != "ACTIVE"):
            _fail("INVITE_NOT_FOUND", "Invite is unavailable", 404)
        membership = membership_for(session, community.id, request.user_id)
        if membership and membership.status in {"ACTIVE", "BANNED"}:
            _fail("JOIN_REQUEST_NOT_ALLOWED", "Membership is not eligible", 409)
        if membership:
            membership.status = "ACTIVE"
            membership.role = "MEMBER"
            membership.joined_at = utc_now()
            membership.left_at = None
            membership.joined_via_invite_id = invite.id
            membership.updated_at = utc_now()
            membership.version += 1
        else:
            membership = CommunityMembership(
                community_id=community.id, user_id=request.user_id,
                role="MEMBER", joined_via_invite_id=invite.id,
            )
        session.add(membership)
        invite.used_count += 1
        invite.version += 1
        session.add(invite)
        request.status = "APPROVED"
        event_type = "community.join_approved"
    else:
        request.status = "REJECTED"
        event_type = "community.join_rejected"
    request.decided_by = actor_id
    request.version += 1
    request.updated_at = utc_now()
    session.add(request)
    session.add(OutboxEvent(
        aggregate_type="community_join_request", aggregate_id=request.id,
        event_type=event_type,
        payload={"community_id": str(community.id), "user_id": str(request.user_id)},
    ))
    session.commit()
    session.refresh(request)
    return request


def redeem_invite(
    session: Session,
    *,
    raw_token: str,
    user: User,
    idempotency_key: str,
) -> CommunityMembership:
    previous = session.exec(
        select(CommunityInviteRedemption).where(
            CommunityInviteRedemption.user_id == user.id,
            CommunityInviteRedemption.idempotency_key == idempotency_key,
        )
    ).first()
    if previous:
        previous_invite = session.get(CommunityInvite, previous.invite_id)
        if not previous_invite or previous_invite.token_hash != token_hash(raw_token):
            _fail(
                "IDEMPOTENCY_CONFLICT",
                "Idempotency-Key was already used for another invite",
                409,
            )
        membership = session.get(CommunityMembership, previous.membership_id)
        if not membership:
            _fail("MEMBERSHIP_NOT_FOUND", "Membership not found", 404)
        return membership

    statement = select(CommunityInvite).where(
        CommunityInvite.token_hash == token_hash(raw_token)
    )
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    invite = session.exec(statement).first()
    if (
        not settings.LEGACY_INVITE_TOKENS_ENABLED
        or not invite
        # Code invites must go through join_with_code (rate limits, rotation).
        or invite.code is not None
        or invite.status != "ACTIVE"
        or _aware(invite.expires_at) <= utc_now()
        or invite.used_count >= invite.max_uses
    ):
        _fail("INVITE_NOT_FOUND", "Invite is unavailable", 404)
    community = session.get(Community, invite.community_id)
    if not community or community.status != "ACTIVE":
        _fail("INVITE_NOT_FOUND", "Invite is unavailable", 404)
    if community.join_policy == "REQUEST_APPROVAL":
        _fail("JOIN_APPROVAL_REQUIRED", "Apply to join this community", 409)

    if invite.allowed_email_domains:
        email_domain = str(user.email).rsplit("@", 1)[-1].lower()
        if email_domain not in set(invite.allowed_email_domains):
            _fail(
                "INVITE_EMAIL_DOMAIN_FORBIDDEN",
                "This account is not eligible for the invite",
                403,
            )

    membership = membership_for(session, community.id, user.id)
    if membership and membership.status == "BANNED":
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    if membership and membership.status == "ACTIVE":
        return membership

    if membership:
        membership.status = "ACTIVE"
        membership.role = "MEMBER"
        membership.joined_via_invite_id = invite.id
        membership.joined_at = utc_now()
        membership.left_at = None
        membership.banned_at = None
        membership.updated_at = utc_now()
        membership.version += 1
        session.add(membership)
    else:
        membership = CommunityMembership(
            community_id=community.id,
            user_id=user.id,
            role=invite.default_role,
            status="ACTIVE",
            joined_via_invite_id=invite.id,
        )
        session.add(membership)
        session.flush()

    invite.used_count += 1
    invite.version += 1
    session.add(invite)
    redemption = CommunityInviteRedemption(
        invite_id=invite.id,
        community_id=community.id,
        user_id=user.id,
        membership_id=membership.id,
        idempotency_key=idempotency_key,
    )
    session.add(redemption)
    session.add(
        OutboxEvent(
            aggregate_type="community_membership",
            aggregate_id=membership.id,
            event_type="community.membership.joined",
            payload={
                "community_id": str(community.id),
                "membership_id": str(membership.id),
                "user_id": str(user.id),
                "invite_id": str(invite.id),
            },
        )
    )
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        _fail("INVITE_REDEMPTION_CONFLICT", "Invite redemption conflicted", 409)
        raise AssertionError from exc
    session.refresh(membership)
    return membership


def list_memberships(
    session: Session, *, community_id: uuid.UUID, actor_id: uuid.UUID
) -> list[CommunityMembership]:
    community_for_member(session, community_id=community_id, user_id=actor_id)
    return list(
        session.exec(
            select(CommunityMembership)
            .where(CommunityMembership.community_id == community_id)
            .order_by(col(CommunityMembership.created_at), col(CommunityMembership.id))
        ).all()
    )


def list_invites(
    session: Session, *, community_id: uuid.UUID, actor_id: uuid.UUID
) -> list[CommunityInvite]:
    community = community_for_member(
        session, community_id=community_id, user_id=actor_id
    )
    if not can_manage_community(session, community, actor_id):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    return list(
        session.exec(
            select(CommunityInvite)
            .where(CommunityInvite.community_id == community_id)
            .order_by(col(CommunityInvite.created_at).desc())
        ).all()
    )


def revoke_invite(
    session: Session,
    *,
    community_id: uuid.UUID,
    invite_id: uuid.UUID,
    actor_id: uuid.UUID,
) -> CommunityInvite:
    community = community_for_member(
        session, community_id=community_id, user_id=actor_id
    )
    if not can_manage_community(session, community, actor_id):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    invite = session.get(CommunityInvite, invite_id)
    if not invite or invite.community_id != community_id:
        _fail("INVITE_NOT_FOUND", "Invite not found", 404)
    if invite.code is not None:
        # Revoking a code must also issue its replacement atomically.
        _fail(
            "USE_INVITE_CODE_REVOKE",
            "Revoke the current code with invite-code:revoke",
            409,
        )
    if invite.status != "REVOKED":
        invite.status = "REVOKED"
        invite.revoked_at = utc_now()
        invite.version += 1
        session.add(invite)
        session.add(
            OutboxEvent(
                aggregate_type="community_invite",
                aggregate_id=invite.id,
                event_type="community.invite.revoked",
                payload={"community_id": str(community_id)},
            )
        )
        session.commit()
        session.refresh(invite)
    return invite


def update_member_role(
    session: Session,
    *,
    community_id: uuid.UUID,
    target_user_id: uuid.UUID,
    actor_id: uuid.UUID,
    role: str,
) -> CommunityMembership:
    community = community_for_member(
        session, community_id=community_id, user_id=actor_id
    )
    if not can_manage_roles(session, community, actor_id):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    membership = membership_for(session, community_id, target_user_id)
    if not membership or membership.status != "ACTIVE" or membership.role == "OWNER":
        _fail("MEMBERSHIP_NOT_FOUND", "Membership not found", 404)
    membership.role = role
    membership.version += 1
    membership.updated_at = utc_now()
    session.add(membership)
    session.add(
        OutboxEvent(
            aggregate_type="community_membership",
            aggregate_id=membership.id,
            event_type="community.membership.role_changed",
            payload={
                "community_id": str(community_id),
                "user_id": str(target_user_id),
                "role": role,
            },
        )
    )
    session.commit()
    session.refresh(membership)
    return membership


def leave_community(
    session: Session, *, community_id: uuid.UUID, user_id: uuid.UUID
) -> CommunityMembership:
    membership = active_membership_for(session, community_id, user_id)
    if not membership:
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    if membership.role == "OWNER":
        _fail(
            "COMMUNITY_OWNER_CANNOT_LEAVE",
            "Transfer community ownership before leaving",
            409,
        )
    membership.status = "LEFT"
    membership.left_at = utc_now()
    membership.updated_at = utc_now()
    membership.version += 1
    session.add(membership)
    _pause_member_capabilities(session, community_id, user_id)
    session.add(
        OutboxEvent(
            aggregate_type="community_membership",
            aggregate_id=membership.id,
            event_type="community.membership.left",
            payload={"community_id": str(community_id), "user_id": str(user_id)},
        )
    )
    session.commit()
    session.refresh(membership)
    return membership


def ban_member(
    session: Session,
    *,
    community_id: uuid.UUID,
    target_user_id: uuid.UUID,
    actor_id: uuid.UUID,
    commit: bool = True,
) -> CommunityMembership:
    community = community_for_member(
        session, community_id=community_id, user_id=actor_id
    )
    actor_membership = active_membership_for(session, community_id, actor_id)
    target = membership_for(session, community_id, target_user_id)
    if (
        not actor_membership
        or actor_membership.role not in {"OWNER", "MODERATOR"}
        or not target
        or target.status != "ACTIVE"
        or target.role == "OWNER"
        or (actor_membership.role == "MODERATOR" and target.role == "MODERATOR")
    ):
        _fail("MEMBERSHIP_NOT_FOUND", "Membership not found", 404)
    target.status = "BANNED"
    target.banned_at = utc_now()
    target.updated_at = utc_now()
    target.version += 1
    session.add(target)
    _pause_member_capabilities(session, community_id, target_user_id)
    session.add(
        OutboxEvent(
            aggregate_type="community_membership",
            aggregate_id=target.id,
            event_type="community.membership.banned",
            payload={
                "community_id": str(community.id),
                "user_id": str(target_user_id),
                "actor_id": str(actor_id),
            },
        )
    )
    if commit:
        session.commit()
    else:
        session.flush()
    session.refresh(target)
    return target


def _pause_member_capabilities(
    session: Session, community_id: uuid.UUID, user_id: uuid.UUID
) -> None:
    for offer in session.exec(
        select(Offer).where(
            Offer.community_id == community_id,
            Offer.owner_id == user_id,
            Offer.status == "ACTIVE",
        )
    ).all():
        offer.status = "PAUSED"
        offer.updated_at = utc_now()
        offer.version += 1
        session.add(offer)
        session.add(
            OutboxEvent(
                aggregate_type="offer",
                aggregate_id=offer.id,
                event_type="OFFER_PAUSED",
                payload={"offer_id": str(offer.id), "version": offer.version},
            )
        )


def archive_community(
    session: Session, *, community_id: uuid.UUID, actor_id: uuid.UUID
) -> Community:
    community = community_for_member(
        session, community_id=community_id, user_id=actor_id
    )
    if community.owner_id != actor_id:
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    if community.status != "ARCHIVED":
        community.status = "ARCHIVED"
        community.updated_at = utc_now()
        community.version += 1
        session.add(community)
        session.add(
            OutboxEvent(
                aggregate_type="community",
                aggregate_id=community.id,
                event_type="community.archived",
                payload={"community_id": str(community.id)},
            )
        )
        session.commit()
        session.refresh(community)
    return community
