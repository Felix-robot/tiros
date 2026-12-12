"""Tiros MVP community invite codes.

Product rules (Tiros 产品文档包 4.3, confirmed 2026-12-09/10):

* a community has exactly one current code: 6 characters, upper-case letters and
  digits without the look-alikes 0/O/1/I;
* a code admits at most ``INVITE_CODE_MAX_USES`` (10) people, counted only when
  a join succeeds, and lives ``INVITE_CODE_TTL_DAYS`` (7) days;
* when a code expires, is used up or is revoked, a new one replaces it
  immediately (expiry is detected lazily on the next read or join attempt);
* every member can see the current code and its QR link; only the owner and
  moderators can revoke it or read the history;
* joining needs no approval; the QR code encodes ``FRONTEND_HOST/join/<code>``
  so it obeys exactly the same rules as the typed code;
* expired, used-up, revoked and banned cases all answer "邀请码不可用" so a
  user cannot infer that they were banned;
* failed attempts are throttled per account, per device and per IP.
"""

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import NoReturn

from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from app.agent.models import OutboxEvent
from app.community.models import (
    Community,
    CommunityInvite,
    CommunityInviteRedemption,
    CommunityMembership,
    InviteCodeAttempt,
    utc_now,
)
from app.community.policy import (
    active_membership_for,
    can_manage_community,
    membership_for,
)
from app.community.service import CommunityError, _aware, member_count, token_hash
from app.core.config import settings
from app.messaging.models import CommunityRoom
from app.models import User

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
_CODE_PATTERN = re.compile(rf"^[{CODE_ALPHABET}]{{{CODE_LENGTH}}}$")
DEFAULT_ROOM_NAME = "群聊"
CONTACT_PREVIEW_LIMIT = 10

INVITE_UNAVAILABLE = ("INVITE_UNAVAILABLE", "邀请码不可用")


def _fail(code: str, message: str, status_code: int = 400) -> NoReturn:
    raise CommunityError(code, message, status_code)


def _unavailable() -> NoReturn:
    _fail(*INVITE_UNAVAILABLE, 404)


def normalize_code(raw: str) -> str | None:
    """Return the canonical code, or None when the input is not a 6-char code."""

    cleaned = re.sub(r"[\s-]", "", raw or "").upper()
    return cleaned if _CODE_PATTERN.match(cleaned) else None


def generate_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def join_url(code: str) -> str:
    return f"{settings.FRONTEND_HOST.rstrip('/')}/join/{code}"


def _lock_community(session: Session, community_id: uuid.UUID) -> Community | None:
    statement = select(Community).where(Community.id == community_id)
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    return session.exec(statement).first()


def _retire(invite: CommunityInvite, status: str) -> None:
    now = utc_now()
    invite.status = status
    invite.retired_at = now
    if status == "REVOKED":
        invite.revoked_at = now
    invite.version += 1


def _community_invite_bounds(session: Session, community: Community) -> tuple[int, int]:
    """Return (max_uses, ttl_days) for a community's invite code.

    Paid communities (club=2000, event=3000) automatically admit up to their
    plan's effective_max_members and live at least 30 days so a shared QR code
    never dies mid-event.
    """
    from app.billing.service import effective_max_members

    plan_cap = effective_max_members(session, community)
    # Only auto-expand above INVITE_CODE_MAX_USES when the community has a paid
    # plan (plan_cap > COMMUNITY_DEFAULT_MAX_MEMBERS).
    if plan_cap > settings.COMMUNITY_DEFAULT_MAX_MEMBERS:
        return max(settings.INVITE_CODE_MAX_USES, plan_cap), max(
            settings.INVITE_CODE_TTL_DAYS, 30
        )
    return settings.INVITE_CODE_MAX_USES, settings.INVITE_CODE_TTL_DAYS


def _maybe_expand_invite_cap(
    session: Session, community: Community, invite: CommunityInvite, now: datetime
) -> None:
    """If a community upgraded to a paid plan after generating its QR code,
    expand the active code's max_uses in place so existing QR images stay valid.
    """
    if invite.status != "ACTIVE" or _aware(invite.expires_at) <= now:
        return
    target_max, _ = _community_invite_bounds(session, community)
    if invite.max_uses < target_max:
        invite.max_uses = target_max
        invite.version += 1
        session.add(invite)


def _new_code_invite(
    session: Session, community: Community, created_by: uuid.UUID
) -> CommunityInvite:
    max_uses, ttl_days = _community_invite_bounds(session, community)
    for _ in range(20):
        code = generate_code()
        if session.exec(
            select(CommunityInvite.id).where(CommunityInvite.code == code)
        ).first():
            continue
        invite = CommunityInvite(
            community_id=community.id,
            created_by=created_by,
            code=code,
            # Keeps the legacy NOT NULL/UNIQUE column satisfied; the legacy
            # token path refuses rows that carry a code.
            token_hash=token_hash(f"invite-code:{code}:{uuid.uuid4()}"),
            max_uses=max_uses,
            expires_at=utc_now() + timedelta(days=ttl_days),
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
        return invite
    raise RuntimeError("Could not allocate a unique invite code")


def _code_is_usable(invite: CommunityInvite, now: datetime) -> bool:
    return (
        invite.status == "ACTIVE"
        and _aware(invite.expires_at) > now
        and invite.used_count < invite.max_uses
    )


def _settle_and_get_current(session: Session, community: Community) -> CommunityInvite:
    """Retire stale codes and return the single usable code, creating one.

    Callers must hold the community row lock (``_lock_community``) and commit.
    """

    now = utc_now()
    usable: CommunityInvite | None = None
    active = session.exec(
        select(CommunityInvite)
        .where(
            CommunityInvite.community_id == community.id,
            CommunityInvite.status == "ACTIVE",
            col(CommunityInvite.code).is_not(None),
        )
        .order_by(col(CommunityInvite.created_at).desc(), col(CommunityInvite.id))
    ).all()
    for invite in active:
        _maybe_expand_invite_cap(session, community, invite, now)
        if usable is None and _code_is_usable(invite, now):
            usable = invite
            continue
        if _aware(invite.expires_at) <= now:
            _retire(invite, "EXPIRED")
        elif invite.used_count >= invite.max_uses:
            _retire(invite, "EXHAUSTED")
        else:
            # A second usable code can only appear through a race on SQLite
            # or manual data edits; the newest one wins.
            _retire(invite, "REVOKED")
        session.add(invite)
    if usable is None:
        usable = _new_code_invite(session, community, community.owner_id)
    return usable


@dataclass(frozen=True)
class InviteCodeView:
    invite: CommunityInvite
    community: Community
    can_manage: bool


def current_invite_code(
    session: Session, *, community_id: uuid.UUID, viewer_id: uuid.UUID
) -> InviteCodeView:
    if not active_membership_for(session, community_id, viewer_id):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    community = _lock_community(session, community_id)
    if not community or community.status != "ACTIVE":
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    invite = _settle_and_get_current(session, community)
    session.commit()
    session.refresh(invite)
    session.refresh(community)
    return InviteCodeView(
        invite=invite,
        community=community,
        can_manage=can_manage_community(session, community, viewer_id),
    )


def invite_code_history(
    session: Session, *, community_id: uuid.UUID, actor_id: uuid.UUID
) -> list[CommunityInvite]:
    community = session.get(Community, community_id)
    if (
        not community
        or not active_membership_for(session, community_id, actor_id)
        or not can_manage_community(session, community, actor_id)
    ):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    # Settle first so an expired current code is shown as expired.
    current_invite_code(session, community_id=community_id, viewer_id=actor_id)
    return list(
        session.exec(
            select(CommunityInvite)
            .where(
                CommunityInvite.community_id == community_id,
                col(CommunityInvite.code).is_not(None),
            )
            .order_by(col(CommunityInvite.created_at).desc(), col(CommunityInvite.id))
            .limit(50)
        ).all()
    )


def revoke_current_code(
    session: Session, *, community_id: uuid.UUID, actor_id: uuid.UUID
) -> InviteCodeView:
    community = _lock_community(session, community_id)
    if (
        not community
        or community.status != "ACTIVE"
        or not active_membership_for(session, community_id, actor_id)
        or not can_manage_community(session, community, actor_id)
    ):
        _fail("COMMUNITY_NOT_FOUND", "Community not found", 404)
    current = _settle_and_get_current(session, community)
    _retire(current, "REVOKED")
    session.add(current)
    session.add(
        OutboxEvent(
            aggregate_type="community_invite",
            aggregate_id=current.id,
            event_type="community.invite.revoked",
            payload={"community_id": str(community_id), "actor_id": str(actor_id)},
        )
    )
    session.flush()
    replacement = _new_code_invite(session, community, actor_id)
    session.commit()
    session.refresh(replacement)
    session.refresh(community)
    return InviteCodeView(invite=replacement, community=community, can_manage=True)


# --------------------------------------------------------------------------
# Attempt throttling
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ClientFingerprint:
    ip: str | None = None
    device_id: str | None = None


def _scope_key(kind: str, value: str) -> str:
    return hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()


def _scopes(
    user_id: uuid.UUID | None, client: ClientFingerprint
) -> list[tuple[str, int]]:
    scopes: list[tuple[str, int]] = []
    if user_id is not None:
        scopes.append(
            (
                _scope_key("user", str(user_id)),
                settings.INVITE_ATTEMPT_MAX_FAILURES_PER_USER,
            )
        )
    if client.device_id:
        scopes.append(
            (
                _scope_key("device", client.device_id[:128]),
                settings.INVITE_ATTEMPT_MAX_FAILURES_PER_DEVICE,
            )
        )
    if client.ip:
        scopes.append(
            (_scope_key("ip", client.ip), settings.INVITE_ATTEMPT_MAX_FAILURES_PER_IP)
        )
    return scopes


def ensure_not_throttled(
    session: Session, user_id: uuid.UUID | None, client: ClientFingerprint
) -> None:
    since = utc_now() - timedelta(minutes=settings.INVITE_ATTEMPT_WINDOW_MINUTES)
    for key, limit in _scopes(user_id, client):
        failures = session.exec(
            select(func.count())
            .select_from(InviteCodeAttempt)
            .where(
                InviteCodeAttempt.scope_key == key,
                col(InviteCodeAttempt.succeeded).is_(False),
                InviteCodeAttempt.created_at >= since,
            )
        ).one()
        if int(failures) >= limit:
            _fail("INVITE_RATE_LIMITED", "尝试次数过多，请稍后再试", 429)


def record_attempt(
    session: Session,
    user_id: uuid.UUID | None,
    client: ClientFingerprint,
    *,
    succeeded: bool,
) -> None:
    for key, _ in _scopes(user_id, client):
        session.add(InviteCodeAttempt(scope_key=key, succeeded=succeeded))


def _fail_attempt(
    session: Session,
    user_id: uuid.UUID | None,
    client: ClientFingerprint,
    code: str,
    message: str,
    status_code: int,
) -> NoReturn:
    # The failure must survive the error response, so it is committed alone.
    session.rollback()
    record_attempt(session, user_id, client, succeeded=False)
    session.commit()
    _fail(code, message, status_code)


def prune_attempts(session: Session, *, older_than_days: int = 2) -> int:
    cutoff = utc_now() - timedelta(days=older_than_days)
    result = session.execute(
        delete(InviteCodeAttempt).where(col(InviteCodeAttempt.created_at) < cutoff)
    )
    session.commit()
    return int(getattr(result, "rowcount", 0) or 0)


# --------------------------------------------------------------------------
# Preview and join
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class InvitePreview:
    community: Community
    invite: CommunityInvite
    owner_name: str | None
    member_count: int
    already_member: bool = False


def preview_code(
    session: Session,
    raw_code: str,
    *,
    user_id: uuid.UUID,
    client: ClientFingerprint,
) -> InvitePreview:
    """Confirmation page data (界面2). Requires login so that guessing is
    throttled per account and a banned viewer sees the same "邀请码不可用"
    here as on join (no way to tell a ban apart from an expired code)."""

    ensure_not_throttled(session, user_id, client)
    code = normalize_code(raw_code)
    if code is None:
        _fail_attempt(
            session, user_id, client, "INVITE_CODE_FORMAT", "请输入 6 位邀请码", 422
        )
    invite = session.exec(
        select(CommunityInvite).where(CommunityInvite.code == code)
    ).first()
    community = session.get(Community, invite.community_id) if invite else None
    if invite is None or community is None or community.status != "ACTIVE":
        _fail_attempt(session, user_id, client, *INVITE_UNAVAILABLE, 404)
    membership = membership_for(session, invite.community_id, user_id)
    if membership is not None and membership.status == "BANNED":
        _fail_attempt(session, user_id, client, *INVITE_UNAVAILABLE, 404)
    already_member = membership is not None and membership.status == "ACTIVE"
    now = utc_now()
    _maybe_expand_invite_cap(session, community, invite, now)
    # Members may open an old link; everyone else needs a code that still works.
    if not already_member and not _code_is_usable(invite, now):
        _fail_attempt(session, user_id, client, *INVITE_UNAVAILABLE, 404)
    owner = session.get(User, community.owner_id)
    return InvitePreview(
        community=community,
        invite=invite,
        owner_name=_display_name(owner),
        member_count=member_count(session, community.id),
        already_member=already_member,
    )


def _display_name(user: User | None) -> str | None:
    if user is None:
        return None
    if user.full_name and user.full_name.strip():
        return user.full_name.strip()
    return None


@dataclass(frozen=True)
class JoinResult:
    status: str  # JOINED | ALREADY_MEMBER
    membership: CommunityMembership
    community: Community
    room_id: uuid.UUID
    contact_names: list[str]
    contact_total: int


def ensure_default_room(session: Session, community: Community) -> CommunityRoom:
    """Tiros treats a community and its group chat as one thing.

    The default room is the oldest active GENERAL room; one is created on
    demand for communities made before this rule existed.
    """

    room = session.exec(
        select(CommunityRoom)
        .where(
            CommunityRoom.community_id == community.id,
            CommunityRoom.status == "ACTIVE",
            CommunityRoom.room_type == "GENERAL",
        )
        .order_by(col(CommunityRoom.created_at), col(CommunityRoom.id))
    ).first()
    if room:
        return room
    name = DEFAULT_ROOM_NAME
    if session.exec(
        select(CommunityRoom.id).where(
            CommunityRoom.community_id == community.id, CommunityRoom.name == name
        )
    ).first():
        name = f"{DEFAULT_ROOM_NAME}-{secrets.token_hex(2)}"
    room = CommunityRoom(
        community_id=community.id,
        name=name,
        room_type="GENERAL",
        created_by=community.owner_id,
    )
    session.add(room)
    session.flush()
    session.add(
        OutboxEvent(
            aggregate_type="community_room",
            aggregate_id=room.id,
            event_type="room.created",
            payload={"room_id": str(room.id), "community_id": str(community.id)},
        )
    )
    return room


def contacts_in_community(
    session: Session, *, community_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[list[str], int]:
    """Names of the user's contacts who are active members, at most 10.

    A contact (联系人) is someone with an ACCEPTED connection in either
    direction; Tiros has no separate friend graph in this release.
    """

    from app.persona.service import contact_ids as contacts_of

    contact_ids = contacts_of(session, user_id)
    if not contact_ids:
        return [], 0
    members = session.exec(
        select(User)
        .join(CommunityMembership, col(CommunityMembership.user_id) == User.id)
        .where(
            CommunityMembership.community_id == community_id,
            CommunityMembership.status == "ACTIVE",
            col(User.id).in_(contact_ids),
        )
        .order_by(col(CommunityMembership.joined_at), col(User.id))
    ).all()
    names = [_display_name(user) or "联系人" for user in members]
    return names[:CONTACT_PREVIEW_LIMIT], len(names)


def _result(
    session: Session,
    *,
    status: str,
    membership: CommunityMembership,
    community: Community,
    user_id: uuid.UUID,
) -> JoinResult:
    room = ensure_default_room(session, community)
    session.commit()
    session.refresh(membership)
    names, total = contacts_in_community(
        session, community_id=community.id, user_id=user_id
    )
    return JoinResult(
        status=status,
        membership=membership,
        community=community,
        room_id=room.id,
        contact_names=names,
        contact_total=total,
    )


def join_with_code(
    session: Session,
    *,
    raw_code: str,
    user: User,
    idempotency_key: str,
    client: ClientFingerprint,
) -> JoinResult:
    ensure_not_throttled(session, user.id, client)
    code = normalize_code(raw_code)
    if code is None:
        _fail_attempt(
            session, user.id, client, "INVITE_CODE_FORMAT", "请输入 6 位邀请码", 422
        )

    replay = session.exec(
        select(CommunityInviteRedemption).where(
            CommunityInviteRedemption.user_id == user.id,
            CommunityInviteRedemption.idempotency_key == idempotency_key,
        )
    ).first()
    if replay:
        replay_invite = session.get(CommunityInvite, replay.invite_id)
        if not replay_invite or replay_invite.code != code:
            _fail(
                "IDEMPOTENCY_CONFLICT",
                "Idempotency-Key was already used for another invite",
                409,
            )
        membership = session.get(CommunityMembership, replay.membership_id)
        community = session.get(Community, replay.community_id)
        if (
            membership is not None
            and community is not None
            and community.status == "ACTIVE"
            and membership.status == "ACTIVE"
        ):
            return _result(
                session,
                status="JOINED",
                membership=membership,
                community=community,
                user_id=user.id,
            )
        # The person left or was banned since: evaluate like a fresh attempt
        # (a ban answers "邀请码不可用"; a leave rejoins without a new charge).

    located = session.exec(
        select(CommunityInvite.community_id).where(CommunityInvite.code == code)
    ).first()
    if located is None:
        _fail_attempt(session, user.id, client, *INVITE_UNAVAILABLE, 404)
    # Lock order is always community -> invite (same as rotation/revoke), so
    # concurrent joins and revocations cannot deadlock on PostgreSQL.
    community = _lock_community(session, located)
    if community is None or community.status != "ACTIVE":
        _fail_attempt(session, user.id, client, *INVITE_UNAVAILABLE, 404)
    statement = select(CommunityInvite).where(CommunityInvite.code == code)
    if session.get_bind().dialect.name != "sqlite":
        statement = statement.with_for_update()
    invite = session.exec(statement).first()
    if invite is None:
        _fail_attempt(session, user.id, client, *INVITE_UNAVAILABLE, 404)
    # A member opening an old link learns they are already in (产品规则: 「你已
    # 在该群聊中」) even if that code has expired or run out since.
    membership = membership_for(session, community.id, user.id)
    if membership and membership.status == "BANNED":
        _fail_attempt(session, user.id, client, *INVITE_UNAVAILABLE, 404)
    if membership and membership.status == "ACTIVE":
        record_attempt(session, user.id, client, succeeded=True)
        return _result(
            session,
            status="ALREADY_MEMBER",
            membership=membership,
            community=community,
            user_id=user.id,
        )
    now = utc_now()
    _maybe_expand_invite_cap(session, community, invite, now)
    if not _code_is_usable(invite, now):
        if invite.status == "ACTIVE":
            # Lazy rotation: the stale code is retired and replaced now, then
            # the caller still gets the uniform "unavailable" answer.
            _settle_and_get_current(session, community)
            session.commit()
        _fail_attempt(session, user.id, client, *INVITE_UNAVAILABLE, 404)

    if (
        settings.COMMUNITY_JOIN_APPROVAL_ENABLED
        and community.join_policy == "REQUEST_APPROVAL"
    ):
        # With V6 join approval switched on, a code must not bypass review.
        session.rollback()
        _fail("JOIN_APPROVAL_REQUIRED", "该群需要管理员审核，请提交入群申请", 409)
    from app.billing.service import effective_max_members

    if member_count(session, community.id) >= effective_max_members(session, community):
        session.rollback()
        _fail("COMMUNITY_FULL", "该群聊人数已满", 409)

    earlier_redemption = session.exec(
        select(CommunityInviteRedemption).where(
            CommunityInviteRedemption.invite_id == invite.id,
            CommunityInviteRedemption.user_id == user.id,
        )
    ).first()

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

    if earlier_redemption is None:
        # Only a person's first successful join with this code consumes a use,
        # so leaving and rejoining cannot burn the community's places.
        invite.used_count += 1
        invite.version += 1
        session.add(
            CommunityInviteRedemption(
                invite_id=invite.id,
                community_id=community.id,
                user_id=user.id,
                membership_id=membership.id,
                idempotency_key=idempotency_key,
            )
        )
        if invite.used_count >= invite.max_uses:
            _retire(invite, "EXHAUSTED")
            session.add(invite)
            session.flush()
            _new_code_invite(session, community, community.owner_id)
        session.add(invite)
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
    record_attempt(session, user.id, client, succeeded=True)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        _fail("INVITE_REDEMPTION_CONFLICT", "Invite redemption conflicted", 409)
        raise AssertionError from exc
    return _result(
        session,
        status="JOINED",
        membership=membership,
        community=community,
        user_id=user.id,
    )
