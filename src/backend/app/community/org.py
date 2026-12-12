"""社团版 / 赛事版的群工具（套餐开关在 billing/plans.py）。

- 群公告（社团版起）：管理员设一条置顶公告，聊天顶部显示；每次设置在群里发一条
  GROUP_NOTICE 消息，成员按未读收到一次。
- @所有人：社团版、赛事版群主和管理员不限；免费群只有群主能用，每天 1 次。
- 主办方群发（赛事版）：群里一条 GROUP_NOTICE 卡片，每天最多 3 次；选「同时提醒」时
  消息带 @所有人，免打扰选「仅 @我」的成员也会被提醒，选「不提醒」的不会。
- 组队卡片和组队统计（赛事版）。
"""

import re
import uuid
from typing import NoReturn

from sqlmodel import Session, col, func, select

from app.agent.models import OutboxEvent
from app.billing import plans as P
from app.billing.service import community_limits
from app.community.models import Community, CommunityMembership
from app.community.org_models import CommunityAnnouncement, TeamCard, utc_now
from app.community.policy import active_membership_for
from app.messaging.models import CommunityMessage, CommunityRoom

AT_ALL = "@所有人"
FREE_AT_ALL_PER_DAY = 1
BROADCASTS_PER_DAY = 3
ANNOUNCE_MAX = 500
NOTICE_KIND = "GROUP_NOTICE"


class OrgError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code, self.message, self.status_code = code, message, status_code


def _fail(code: str, message: str, status_code: int = 400) -> NoReturn:
    raise OrgError(code, message, status_code)


def _day_start():  # noqa: ANN202
    from app.agent.quota import local_day_bounds

    return local_day_bounds()[0]


def features(session: Session, community: Community) -> frozenset[str]:
    return community_limits(session, community).features


def member_of(
    session: Session, community_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[Community, CommunityMembership]:
    community = session.get(Community, community_id)
    membership = active_membership_for(session, community_id, user_id)
    if community is None or community.status != "ACTIVE" or membership is None:
        _fail("COMMUNITY_NOT_FOUND", "找不到这个群", 404)
    return community, membership


def is_admin(membership: CommunityMembership) -> bool:
    return membership.role in {"OWNER", "MODERATOR"}


def need_admin(membership: CommunityMembership) -> None:
    if not is_admin(membership):
        _fail("NOT_ADMIN", "只有群主或管理员能用", 403)


def need_feature(session: Session, community: Community, feature: str) -> None:
    if feature not in features(session, community):
        name = (
            "赛事版"
            if feature in {P.F_TEAM_MATCHING, P.F_BROADCAST, P.F_TEAM_STATS}
            else "社团版"
        )
        _fail(
            "PLAN_REQUIRED",
            f"这是{name}的功能，群主或管理员可以在「管理 → 群套餐」开通",
            402,
        )


# ---- @所有人 -------------------------------------------------------------------


def at_all_used_today(session: Session, community_id: uuid.UUID) -> int:
    return int(
        session.exec(
            select(func.count())
            .select_from(CommunityMessage)
            .where(
                CommunityMessage.community_id == community_id,
                CommunityMessage.kind == "USER",
                col(CommunityMessage.content).contains(AT_ALL),
                col(CommunityMessage.created_at) >= _day_start(),
            )
        ).one()
    )


def at_all_state(
    session: Session, community: Community, membership: CommunityMembership
) -> tuple[bool, int | None]:
    """(能不能用, 今天还剩几次；None 表示不限)。"""
    if P.F_ANNOUNCE in features(session, community):
        return is_admin(membership), None
    if membership.role != "OWNER":
        return False, 0
    left = max(0, FREE_AT_ALL_PER_DAY - at_all_used_today(session, community.id))
    return left > 0, left


def check_at_all(
    session: Session,
    community: Community,
    membership: CommunityMembership,
    content: str,
) -> None:
    """发群消息前调用（messaging.service.send_message）。不能用时直接报中文原因。"""
    if AT_ALL not in content:
        return
    paid = P.F_ANNOUNCE in features(session, community)
    ok, _ = at_all_state(session, community, membership)
    if ok:
        return
    if paid:
        _fail("AT_ALL_FORBIDDEN", "只有群主和管理员能 @所有人", 403)
    if membership.role != "OWNER":
        _fail("AT_ALL_FORBIDDEN", "免费群只有群主能 @所有人", 403)
    _fail(
        "AT_ALL_LIMIT",
        "免费群每天只能 @所有人 1 次，开通社团版后群主和管理员不限次数",
        429,
    )


# ---- 群里的通知消息 --------------------------------------------------------------


def _main_room(session: Session, community_id: uuid.UUID) -> CommunityRoom:
    rooms = session.exec(
        select(CommunityRoom)
        .where(
            CommunityRoom.community_id == community_id, CommunityRoom.status == "ACTIVE"
        )
        .order_by(col(CommunityRoom.created_at), col(CommunityRoom.id))
    ).all()
    room = next(
        (r for r in rooms if r.room_type == "GENERAL"), rooms[0] if rooms else None
    )
    if room is None:
        _fail("ROOM_NOT_FOUND", "这个群还没有聊天", 404)
    return room


def post_notice(
    session: Session,
    community: Community,
    actor_id: uuid.UUID,
    content: str,
    content_json: dict[str, object],
) -> CommunityMessage:
    """以操作人的身份在群里发一条 GROUP_NOTICE 消息（不提交）。"""
    from app.messaging.service import _append_room_event, _locked_room

    room = _locked_room(session, _main_room(session, community.id).id)
    room.next_message_seq += 1
    message = CommunityMessage(
        room_id=room.id,
        community_id=community.id,
        sender_id=actor_id,
        seq=room.next_message_seq,
        client_message_id=uuid.uuid4(),
        payload_hash="group-notice",
        content=content,
        content_json=content_json,
        kind=NOTICE_KIND,
    )
    session.add(message)
    session.flush()
    event = _append_room_event(
        session,
        room,
        "message.created",
        message_id=message.id,
        payload={"message_id": str(message.id), "message_seq": message.seq},
    )
    session.add(
        OutboxEvent(
            aggregate_type="community_message",
            aggregate_id=message.id,
            event_type="message.created",
            payload={
                "room_id": str(room.id),
                "community_id": str(community.id),
                "message_id": str(message.id),
                "message_seq": message.seq,
                "event_seq": event.seq,
            },
        )
    )
    return message


# ---- 群公告 -------------------------------------------------------------------


def get_announcement(
    session: Session, community_id: uuid.UUID
) -> CommunityAnnouncement | None:
    return session.exec(
        select(CommunityAnnouncement).where(
            CommunityAnnouncement.community_id == community_id
        )
    ).first()


def set_announcement(
    session: Session, community_id: uuid.UUID, actor_id: uuid.UUID, text: str
) -> CommunityAnnouncement | None:
    community, membership = member_of(session, community_id, actor_id)
    need_admin(membership)
    need_feature(session, community, P.F_ANNOUNCE)
    text = text.strip()
    if len(text) > ANNOUNCE_MAX:
        _fail("ANNOUNCE_TOO_LONG", f"公告最多 {ANNOUNCE_MAX} 字")
    row = get_announcement(session, community_id)
    if not text:
        if row is not None:
            session.delete(row)
            session.commit()
        return None
    if row is not None and row.text == text:
        return row
    if row is None:
        row = CommunityAnnouncement(
            community_id=community_id, text=text, updated_by=actor_id
        )
    else:
        row.text, row.updated_by = text, actor_id
        row.updated_at, row.version = utc_now(), row.version + 1
    session.add(row)
    post_notice(
        session,
        community,
        actor_id,
        f"[群公告] {' '.join(text.split())[:200]}",
        {"type": "group_notice", "notice": "announce", "text": text},
    )
    session.commit()
    session.refresh(row)
    return row


# ---- 主办方群发 -----------------------------------------------------------------


def broadcasts_today(session: Session, community_id: uuid.UUID) -> int:
    rows = session.exec(
        select(CommunityMessage.content_json).where(
            CommunityMessage.community_id == community_id,
            CommunityMessage.kind == NOTICE_KIND,
            col(CommunityMessage.created_at) >= _day_start(),
        )
    ).all()
    return sum(
        1 for j in rows if isinstance(j, dict) and j.get("notice") == "broadcast"
    )


def send_broadcast(
    session: Session,
    community_id: uuid.UUID,
    actor_id: uuid.UUID,
    *,
    title: str,
    text: str,
    remind: bool,
) -> CommunityMessage:
    community, membership = member_of(session, community_id, actor_id)
    need_admin(membership)
    need_feature(session, community, P.F_BROADCAST)
    title, text = " ".join(title.split())[:40], text.strip()[:1000]
    if not text:
        _fail("BROADCAST_EMPTY", "写点内容再发")
    if broadcasts_today(session, community_id) >= BROADCASTS_PER_DAY:
        _fail(
            "BROADCAST_LIMIT",
            f"主办方通知每天最多发 {BROADCASTS_PER_DAY} 次，明天再发",
            429,
        )
    head = f"[主办方通知] {title or ' '.join(text.split())[:40]}"
    content = f"{AT_ALL} {head}" if remind else head
    message = post_notice(
        session,
        community,
        actor_id,
        content,
        {
            "type": "group_notice",
            "notice": "broadcast",
            "title": title,
            "text": text,
            "remind": remind,
        },
    )
    session.commit()
    session.refresh(message)
    return message


# ---- 组队 ---------------------------------------------------------------------

ROLE_MAX = 6


def clean_roles(roles: list[str]) -> list[str]:
    out: list[str] = []
    for r in roles:
        r = re.sub(r"\s+", "", r)[:12]
        if r and r not in out:
            out.append(r)
    return out[:ROLE_MAX]


def team_member(
    session: Session, community_id: uuid.UUID, user_id: uuid.UUID
) -> Community:
    community, _ = member_of(session, community_id, user_id)
    need_feature(session, community, P.F_TEAM_MATCHING)
    return community


def list_cards(
    session: Session,
    community_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str | None = None,
) -> list[TeamCard]:
    team_member(session, community_id, user_id)
    rows = session.exec(
        select(TeamCard)
        .where(TeamCard.community_id == community_id)
        .order_by(col(TeamCard.updated_at).desc())
    ).all()
    # 只列还在群里的人
    active = set(
        session.exec(
            select(CommunityMembership.user_id).where(
                CommunityMembership.community_id == community_id,
                CommunityMembership.status == "ACTIVE",
            )
        ).all()
    )
    rows = [r for r in rows if r.user_id in active]
    if role:
        rows = [r for r in rows if r.status == "OPEN" and role in r.roles]
    # 找人中的在前
    return sorted(rows, key=lambda r: r.status != "OPEN")


def save_card(
    session: Session,
    community_id: uuid.UUID,
    user_id: uuid.UUID,
    *,
    skills: str,
    looking_for: str,
    roles: list[str],
    team_size: int,
    have_count: int,
    note: str,
) -> TeamCard:
    team_member(session, community_id, user_id)
    if have_count > team_size:
        _fail("TEAM_COUNT", "已有人数不能比队伍人数多")
    row = session.exec(
        select(TeamCard).where(
            TeamCard.community_id == community_id, TeamCard.user_id == user_id
        )
    ).first()
    if row is None:
        row = TeamCard(community_id=community_id, user_id=user_id)
    else:
        row.version += 1
    row.skills, row.looking_for = skills.strip()[:120], looking_for.strip()[:120]
    row.roles, row.note = clean_roles(roles), note.strip()[:300]
    row.team_size, row.have_count = team_size, have_count
    row.status = "FULL" if have_count >= team_size else "OPEN"
    row.updated_at = utc_now()
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _card(session: Session, card_id: uuid.UUID, user_id: uuid.UUID) -> TeamCard:
    card = session.get(TeamCard, card_id)
    if card is None:
        _fail("TEAM_CARD_NOT_FOUND", "这张组队卡片已经删掉了", 404)
    team_member(session, card.community_id, user_id)
    return card


def set_card_status(
    session: Session, card_id: uuid.UUID, user_id: uuid.UUID, full: bool
) -> TeamCard:
    card = _card(session, card_id, user_id)
    if card.user_id != user_id:
        _fail("NOT_YOUR_CARD", "只有发卡片的人能改", 403)
    card.status = "FULL" if full else "OPEN"
    if full:
        card.have_count = max(card.have_count, card.team_size)
    elif card.have_count >= card.team_size:
        card.have_count = card.team_size - 1
    card.updated_at, card.version = utc_now(), card.version + 1
    session.add(card)
    session.commit()
    session.refresh(card)
    return card


def delete_card(session: Session, card_id: uuid.UUID, user_id: uuid.UUID) -> None:
    card = _card(session, card_id, user_id)
    if card.user_id != user_id:
        _, membership = member_of(session, card.community_id, user_id)
        need_admin(membership)
    session.delete(card)
    session.commit()


def apply_card(
    session: Session, card_id: uuid.UUID, user_id: uuid.UUID, note: str
) -> tuple[TeamCard, str, uuid.UUID | None]:
    """申请加入：记在卡片上；替申请人关注对方（还没关注的话），再私聊发一条带上下文的消息。

    返回 (卡片, "dm" | "follow" | "recorded", 私聊 id)。"""
    from app.content.follows import follow_exists, follow_user, is_blocked
    from app.messaging.contacts import ContactError, contact_view, open_mutual_contact
    from app.messaging.schemas import DirectMessageCreate
    from app.messaging.service import MessagingError, send_direct_message

    card = _card(session, card_id, user_id)
    if card.user_id == user_id:
        _fail("TEAM_OWN_CARD", "这是你自己的卡片")
    if card.status != "OPEN":
        _fail("TEAM_FULL", "这支队已经满了", 409)
    community = session.get(Community, card.community_id)
    first = not any(a.get("user_id") == str(user_id) for a in card.applicants)
    if first:
        card.applicants = [
            *card.applicants,
            {"user_id": str(user_id), "at": utc_now().isoformat()},
        ]
        card.updated_at = utc_now()
        session.add(card)
        session.commit()
        session.refresh(card)
    text = (
        f"[组队申请] 我想加入你在「{community.name if community else '群'}」发的组队"
        + (f"（你想找：{card.looking_for}）" if card.looking_for else "")
        + (f"\n{note.strip()[:200]}" if note.strip() else "")
    )
    if is_blocked(session, user_id, card.user_id):
        return card, "recorded", None
    # 12-12: 关注了就能私信 — follow on the applicant's behalf, then DM with the context
    if not follow_exists(session, user_id, card.user_id):
        follow_user(session, user_id, card.user_id)
    try:
        relation = open_mutual_contact(session, actor_id=user_id, peer_id=card.user_id)
    except ContactError:
        return card, "recorded", None
    conv = contact_view(session, relation, user_id).conversation_id
    if conv is not None:
        if first or note.strip():
            try:
                send_direct_message(
                    session,
                    conversation_id=conv,
                    actor_id=user_id,
                    data=DirectMessageCreate(
                        client_message_id=uuid.uuid4(), content=text
                    ),
                )
            except MessagingError:
                return card, "recorded", None
        return card, "dm", conv
    return card, "recorded", None


def team_stats(
    session: Session, community_id: uuid.UUID, user_id: uuid.UUID
) -> dict[str, object]:
    community, membership = member_of(session, community_id, user_id)
    need_admin(membership)
    need_feature(session, community, P.F_TEAM_STATS)
    members = session.exec(
        select(CommunityMembership)
        .where(
            CommunityMembership.community_id == community_id,
            CommunityMembership.status == "ACTIVE",
        )
        .order_by(col(CommunityMembership.joined_at))
    ).all()
    ids = {m.user_id for m in members}
    cards = [
        c
        for c in session.exec(
            select(TeamCard).where(TeamCard.community_id == community_id)
        ).all()
        if c.user_id in ids
    ]
    teamed = {c.user_id for c in cards if c.status == "FULL"}
    seeking = {c.user_id for c in cards if c.status == "OPEN"}
    for c in cards:
        if c.status == "OPEN":
            seeking |= {uuid.UUID(a["user_id"]) for a in c.applicants if "user_id" in a}
    seeking = (seeking & ids) - teamed
    state = {
        m.user_id: "已组队"
        if m.user_id in teamed
        else "找队中"
        if m.user_id in seeking
        else "未表态"
        for m in members
    }
    return {
        "members": members,
        "cards": cards,
        "state": state,
        "total": len(members),
        "teamed": len(teamed & ids),
        "seeking": len(seeking),
        "silent": len(members) - len(teamed & ids) - len(seeking),
        "card_count": len(cards),
        "open_cards": sum(1 for c in cards if c.status == "OPEN"),
    }
