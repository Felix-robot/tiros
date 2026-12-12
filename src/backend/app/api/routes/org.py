"""社团版 / 赛事版的群工具：群公告、@所有人 状态、主办方群发、组队卡片、组队统计。"""

import csv
import io
import uuid
from datetime import datetime
from typing import NoReturn

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field
from sqlmodel import select

from app.api.deps import CurrentUser, SessionDep
from app.billing import plans as P
from app.community import org as O
from app.community.org_models import TeamCard
from app.content.models import Channel
from app.content.service import avatars_for, names_for

router = APIRouter(tags=["org"])


def fail(e: O.OrgError) -> NoReturn:
    raise HTTPException(
        status_code=e.status_code, detail={"code": e.code, "message": e.message}
    )


class AnnouncementPublic(BaseModel):
    text: str
    updated_at: datetime
    version: int


class OrgChannel(BaseModel):
    id: uuid.UUID
    name: str


class OrgState(BaseModel):
    features: list[str]
    is_admin: bool
    announcement: AnnouncementPublic | None
    can_at_all: bool
    at_all_left: int | None  # None = 不限
    broadcasts_left: int | None  # 赛事版管理员今天还能群发几次
    channel: OrgChannel | None = None  # 这个群开的社群频道


class AnnouncementIn(BaseModel):
    text: str = Field(default="", max_length=2000)


class BroadcastIn(BaseModel):
    title: str = Field(default="", max_length=200)
    text: str = Field(min_length=1, max_length=4000)
    remind: bool = True


class BroadcastOut(BaseModel):
    message_id: uuid.UUID
    left: int


class TeamCardIn(BaseModel):
    skills: str = Field(default="", max_length=400)
    looking_for: str = Field(default="", max_length=400)
    roles: list[str] = Field(default_factory=list, max_length=20)
    team_size: int = Field(ge=2, le=50)
    have_count: int = Field(ge=1, le=50)
    note: str = Field(default="", max_length=1000)


class Applicant(BaseModel):
    user_id: uuid.UUID
    name: str
    avatar_media_id: uuid.UUID | None = None


class TeamCardPublic(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    avatar_media_id: uuid.UUID | None = None
    skills: str
    looking_for: str
    roles: list[str]
    team_size: int
    have_count: int
    note: str
    status: str
    mine: bool
    applied: bool
    applicant_count: int
    applicants: list[Applicant]  # 只有发卡人能看到
    updated_at: datetime


class ApplyIn(BaseModel):
    note: str = Field(default="", max_length=400)


class ApplyOut(BaseModel):
    card: TeamCardPublic
    via: str  # dm / follow / recorded
    conversation_id: uuid.UUID | None


class StatsRow(BaseModel):
    user_id: uuid.UUID
    name: str
    state: str


class TeamStats(BaseModel):
    total: int
    teamed: int
    seeking: int
    silent: int
    card_count: int
    open_cards: int
    rows: list[StatsRow]


def cards_public(
    session: SessionDep, viewer: uuid.UUID, cards: list[TeamCard]
) -> list[TeamCardPublic]:
    ids = {c.user_id for c in cards}
    for c in cards:
        if c.user_id == viewer:
            ids |= {uuid.UUID(a["user_id"]) for a in c.applicants}
    names = names_for(session, viewer, list(ids))
    avatars = avatars_for(session, viewer, list(ids))
    out = []
    for c in cards:
        mine = c.user_id == viewer
        applied = any(a.get("user_id") == str(viewer) for a in c.applicants)
        out.append(
            TeamCardPublic(
                id=c.id,
                user_id=c.user_id,
                name=names.get(c.user_id, ("群成员", None))[0],
                avatar_media_id=avatars.get(c.user_id),
                skills=c.skills,
                looking_for=c.looking_for,
                roles=list(c.roles),
                team_size=c.team_size,
                have_count=c.have_count,
                note=c.note,
                status=c.status,
                mine=mine,
                applied=applied,
                applicant_count=len(c.applicants),
                applicants=[
                    Applicant(
                        user_id=uuid.UUID(a["user_id"]),
                        name=names.get(uuid.UUID(a["user_id"]), ("群成员", None))[0],
                        avatar_media_id=avatars.get(uuid.UUID(a["user_id"])),
                    )
                    for a in c.applicants
                ]
                if mine
                else [],
                updated_at=c.updated_at,
            )
        )
    return out


@router.get("/communities/{community_id}/org", response_model=OrgState)
def get_org_state(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> OrgState:
    """聊天页和管理页一次取齐：套餐功能、公告、@所有人 和群发还能不能用。"""
    try:
        community, membership = O.member_of(session, community_id, current_user.id)
    except O.OrgError as e:
        fail(e)
    feats = O.features(session, community)
    row = O.get_announcement(session, community_id)
    can_at_all, at_all_left = O.at_all_state(session, community, membership)
    admin = O.is_admin(membership)
    return OrgState(
        features=sorted(feats),
        is_admin=admin,
        announcement=AnnouncementPublic(
            text=row.text, updated_at=row.updated_at, version=row.version
        )
        if row and P.F_ANNOUNCE in feats
        else None,
        can_at_all=can_at_all,
        at_all_left=at_all_left,
        broadcasts_left=max(
            0, O.BROADCASTS_PER_DAY - O.broadcasts_today(session, community_id)
        )
        if admin and P.F_BROADCAST in feats
        else None,
        channel=OrgChannel(id=ch.id, name=ch.name) if (ch := session.exec(
            select(Channel).where(Channel.community_id == community_id, Channel.status == "ACTIVE")
        ).first()) else None,
    )


@router.put(
    "/communities/{community_id}/announcement", response_model=AnnouncementPublic | None
)
def put_announcement(
    community_id: uuid.UUID,
    body: AnnouncementIn,
    session: SessionDep,
    current_user: CurrentUser,
) -> AnnouncementPublic | None:
    """空字符串 = 清除公告。设置或修改时群里会多一条「[群公告]」消息。"""
    try:
        row = O.set_announcement(session, community_id, current_user.id, body.text)
    except O.OrgError as e:
        fail(e)
    return (
        AnnouncementPublic(
            text=row.text, updated_at=row.updated_at, version=row.version
        )
        if row
        else None
    )


@router.post(
    "/communities/{community_id}/broadcasts",
    response_model=BroadcastOut,
    status_code=201,
)
def post_broadcast(
    community_id: uuid.UUID,
    body: BroadcastIn,
    session: SessionDep,
    current_user: CurrentUser,
) -> BroadcastOut:
    try:
        msg = O.send_broadcast(
            session,
            community_id,
            current_user.id,
            title=body.title,
            text=body.text,
            remind=body.remind,
        )
    except O.OrgError as e:
        fail(e)
    return BroadcastOut(
        message_id=msg.id,
        left=max(0, O.BROADCASTS_PER_DAY - O.broadcasts_today(session, community_id)),
    )


@router.get(
    "/communities/{community_id}/team-cards", response_model=list[TeamCardPublic]
)
def get_team_cards(
    community_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    role: str | None = None,
) -> list[TeamCardPublic]:
    try:
        cards = O.list_cards(session, community_id, current_user.id, role)
    except O.OrgError as e:
        fail(e)
    return cards_public(session, current_user.id, cards)


@router.put("/communities/{community_id}/team-cards/me", response_model=TeamCardPublic)
def put_my_team_card(
    community_id: uuid.UUID,
    body: TeamCardIn,
    session: SessionDep,
    current_user: CurrentUser,
) -> TeamCardPublic:
    try:
        card = O.save_card(session, community_id, current_user.id, **body.model_dump())
    except O.OrgError as e:
        fail(e)
    return cards_public(session, current_user.id, [card])[0]


@router.post("/team-cards/{card_id}:full", response_model=TeamCardPublic)
def post_card_full(
    card_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> TeamCardPublic:
    try:
        card = O.set_card_status(session, card_id, current_user.id, True)
    except O.OrgError as e:
        fail(e)
    return cards_public(session, current_user.id, [card])[0]


@router.post("/team-cards/{card_id}:reopen", response_model=TeamCardPublic)
def post_card_reopen(
    card_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> TeamCardPublic:
    try:
        card = O.set_card_status(session, card_id, current_user.id, False)
    except O.OrgError as e:
        fail(e)
    return cards_public(session, current_user.id, [card])[0]


@router.delete("/team-cards/{card_id}", status_code=204)
def remove_card(
    card_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Response:
    try:
        O.delete_card(session, card_id, current_user.id)
    except O.OrgError as e:
        fail(e)
    return Response(status_code=204)


@router.post("/team-cards/{card_id}:apply", response_model=ApplyOut)
def post_card_apply(
    card_id: uuid.UUID, body: ApplyIn, session: SessionDep, current_user: CurrentUser
) -> ApplyOut:
    try:
        card, via, conv = O.apply_card(session, card_id, current_user.id, body.note)
    except O.OrgError as e:
        fail(e)
    return ApplyOut(
        card=cards_public(session, current_user.id, [card])[0],
        via=via,
        conversation_id=conv,
    )


def _stats(
    session: SessionDep, community_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[dict, dict]:
    try:
        s = O.team_stats(session, community_id, user_id)
    except O.OrgError as e:
        fail(e)
    names = names_for(session, user_id, [m.user_id for m in s["members"]])
    return s, names


@router.get("/communities/{community_id}/team-stats", response_model=TeamStats)
def get_team_stats(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> TeamStats:
    s, names = _stats(session, community_id, current_user.id)
    order = {"找队中": 0, "未表态": 1, "已组队": 2}
    rows = [
        StatsRow(
            user_id=m.user_id,
            name=names.get(m.user_id, ("群成员", None))[0],
            state=s["state"][m.user_id],
        )
        for m in s["members"]
    ]
    rows.sort(key=lambda r: order[r.state])
    return TeamStats(
        total=s["total"],
        teamed=s["teamed"],
        seeking=s["seeking"],
        silent=s["silent"],
        card_count=s["card_count"],
        open_cards=s["open_cards"],
        rows=rows,
    )


@router.get("/communities/{community_id}/team-stats.csv")
def get_team_stats_csv(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Response:
    s, names = _stats(session, community_id, current_user.id)
    cards = {c.user_id: c for c in s["cards"]}
    buf = io.StringIO()
    buf.write("﻿")  # Excel 打开不乱码
    w = csv.writer(buf)
    w.writerow(["名字", "Tiros 号", "组队情况", "我会", "想找", "队伍人数", "已有人数"])
    for m in s["members"]:
        name, page = names.get(m.user_id, ("", None))
        c = cards.get(m.user_id)
        w.writerow(
            [
                name,
                page.handle if page and page.handle else "",
                s["state"][m.user_id],
                c.skills if c else "",
                c.looking_for if c else "",
                c.team_size if c else "",
                c.have_count if c else "",
            ]
        )
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=team-stats.csv"},
    )
