"""Read receipts, derived from the read cursors that already drive unread counts.

A message is read by someone once their ``last_read_seq`` in that chat is ≥ the
message's seq. 发送已读回执 (``User.read_receipts``) is reciprocal, like
iMessage/WhatsApp: when either side has it off, neither sees the other's
receipts. In groups a member with it off is never counted or listed, and a
viewer with it off sees no group receipts. Blocked people (either direction)
are left out of group counts and lists.
"""

import uuid
from typing import Any

from sqlalchemy import and_, or_
from sqlmodel import Session, col, func, select

from app.agent.models import UserBlock
from app.community.models import CommunityMembership
from app.messaging.models import (
    CommunityMessage,
    CommunityRoom,
    DirectReadCursor,
    MessageReadCursor,
)
from app.models import User

# Above this many possible readers a group shows the count only (no who-read list).
GROUP_LIST_MAX = 200
# Receipts are computed for this many of the viewer's latest messages in a room.
RECENT_MINE = 20


def receipts_on(session: Session, user_id: uuid.UUID) -> bool:
    return bool(
        session.exec(select(User.read_receipts).where(User.id == user_id)).first()
    )


def dm_peer_read_seq(
    session: Session,
    *,
    conversation_id: uuid.UUID,
    viewer_id: uuid.UUID,
    peer_id: uuid.UUID | None,
) -> int | None:
    """How far the other person has read, or None when receipts are off for
    either side (one query for both flags, one for the cursor)."""

    if peer_id is None:
        return None
    flags = dict(
        session.exec(
            select(User.id, User.read_receipts).where(
                col(User.id).in_([viewer_id, peer_id])
            )
        ).all()
    )
    if not flags.get(viewer_id) or not flags.get(peer_id):
        return None
    seq = session.exec(
        select(DirectReadCursor.last_read_seq).where(
            DirectReadCursor.conversation_id == conversation_id,
            DirectReadCursor.user_id == peer_id,
        )
    ).first()
    return seq or 0


def _blocked_with(session: Session, user_id: uuid.UUID) -> set[uuid.UUID]:
    rows = session.exec(
        select(UserBlock.blocker_id, UserBlock.blocked_id).where(
            or_(
                col(UserBlock.blocker_id) == user_id,
                col(UserBlock.blocked_id) == user_id,
            )
        )
    ).all()
    return {b if a == user_id else a for a, b in rows}


def _eligible_membership(viewer_id: uuid.UUID, blocked: set[uuid.UUID]) -> list[Any]:
    """Conditions on CommunityMembership for someone whose receipt counts toward
    ``CommunityMessage``: an active member other than the viewer, who joined by
    the time it was sent and isn't blocked."""

    conds = [
        CommunityMembership.community_id == CommunityMessage.community_id,
        CommunityMembership.status == "ACTIVE",
        CommunityMembership.user_id != viewer_id,
        or_(
            col(CommunityMembership.joined_at).is_(None),
            col(CommunityMembership.joined_at) <= CommunityMessage.created_at,
        ),
    ]
    if blocked:
        conds.append(col(CommunityMembership.user_id).not_in(blocked))
    return conds


def _eligible_user() -> list[Any]:
    """User-side join conditions (kept on the User JOIN so PostgreSQL never sees
    a ``user`` reference before ``JOIN "user"``)."""

    return [
        col(User.id) == CommunityMembership.user_id,
        col(User.read_receipts).is_(True),
        col(User.deactivated_at).is_(None),
    ]


def _counts(
    session: Session,
    viewer_id: uuid.UUID,
    blocked: set[uuid.UUID],
    message_ids: list[uuid.UUID],
) -> dict[uuid.UUID, tuple[int, int]]:
    base = (
        select(CommunityMessage.id, func.count())
        .join(CommunityMembership, and_(*_eligible_membership(viewer_id, blocked)))
        .join(User, and_(*_eligible_user()))
        .where(col(CommunityMessage.id).in_(message_ids))
    )
    totals = dict(session.exec(base.group_by(col(CommunityMessage.id))).all())
    reads = dict(
        session.exec(
            base.join(
                MessageReadCursor,
                and_(
                    col(MessageReadCursor.room_id) == col(CommunityMessage.room_id),
                    col(MessageReadCursor.user_id) == col(CommunityMembership.user_id),
                    col(MessageReadCursor.last_read_seq) >= CommunityMessage.seq,
                ),
            ).group_by(col(CommunityMessage.id))
        ).all()
    )
    return {mid: (reads.get(mid, 0), totals.get(mid, 0)) for mid in message_ids}


def group_read_counts(
    session: Session,
    *,
    room: CommunityRoom,
    viewer_id: uuid.UUID,
) -> dict[uuid.UUID, tuple[int, int]]:
    """message id → (read, possible readers) for the viewer's latest
    ``RECENT_MINE`` messages in the room, in four small queries whatever the size."""

    if not receipts_on(session, viewer_id):
        return {}
    mine = session.exec(
        select(CommunityMessage.id)
        .where(
            CommunityMessage.room_id == room.id,
            CommunityMessage.sender_id == viewer_id,
            CommunityMessage.kind == "USER",
            col(CommunityMessage.deleted_at).is_(None),
        )
        .order_by(col(CommunityMessage.seq).desc())
        .limit(RECENT_MINE)
    ).all()
    if not mine:
        return {}
    return _counts(session, viewer_id, _blocked_with(session, viewer_id), list(mine))


def group_message_readers(
    session: Session,
    *,
    message: CommunityMessage,
    viewer_id: uuid.UUID,
) -> tuple[list[uuid.UUID], list[uuid.UUID], int, int] | None:
    """(read, not yet read, read count, possible readers) for one of the
    viewer's messages; None when the viewer has receipts off. The lists are
    empty (counts only) above GROUP_LIST_MAX possible readers."""

    if not receipts_on(session, viewer_id):
        return None
    blocked = _blocked_with(session, viewer_id)
    rows = session.exec(
        select(CommunityMembership.user_id, MessageReadCursor.last_read_seq)
        .select_from(CommunityMessage)
        .join(CommunityMembership, and_(*_eligible_membership(viewer_id, blocked)))
        .join(User, and_(*_eligible_user()))
        .outerjoin(
            MessageReadCursor,
            and_(
                col(MessageReadCursor.room_id) == col(CommunityMessage.room_id),
                col(MessageReadCursor.user_id) == col(CommunityMembership.user_id),
            ),
        )
        .where(CommunityMessage.id == message.id)
        .limit(GROUP_LIST_MAX + 1)
    ).all()
    if len(rows) > GROUP_LIST_MAX:
        n_read, total = _counts(session, viewer_id, blocked, [message.id])[message.id]
        return [], [], n_read, total
    read = [uid for uid, seq in rows if (seq or 0) >= message.seq]
    unread = [uid for uid, seq in rows if (seq or 0) < message.seq]
    return read, unread, len(read), len(rows)
