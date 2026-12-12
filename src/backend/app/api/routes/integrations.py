"""Community @Tiro custom skills CRUD, Open API keys, and Feishu / external bridges."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlmodel import col, select

from app.agent.models import Profile, utc_now
from app.api.deps import API_KEY_PREFIX, CurrentUser, SessionDep
from app.community.models import Community, CommunityMembership
from app.community.policy import active_membership_for, can_manage_community
from app.community.skills_models import (
    API_KEY_SCOPES,
    CommunityBotSkill,
    UserApiKey,
)
from app.community.skills_service import (
    MAX_SKILLS_PER_COMMUNITY,
    SKILL_PRESETS,
    SkillConfigError,
    detect_bitable_text_field,
    execute_skill,
    mask_skill_config,
    merge_skill_config,
    normalize_trigger,
    send_feishu_webhook_text,
)
from app.compliance.moderation import check_texts
from app.content.models import Channel, Post
from app.content.profiles import PublicProfile, PublicProfileTag
from app.content.service import visible_posts
from app.content.supply_demand import post_supply_demand_view
from app.persona.service import cards_of

router = APIRouter(tags=["integrations"])


class BotSkillPublic(BaseModel):
    id: uuid.UUID
    community_id: uuid.UUID
    name: str
    trigger: str
    description: str
    skill_type: str
    config_json: dict[str, object]
    enabled: bool
    created_at: datetime
    updated_at: datetime


class BotSkillsListPublic(BaseModel):
    can_manage: bool
    items: list[BotSkillPublic]
    presets: list[dict[str, Any]]


class BotSkillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    trigger: str = Field(min_length=1, max_length=32)
    description: str = Field(default="", max_length=240)
    skill_type: str = Field(default="PROMPT", max_length=24)
    config_json: dict[str, object] = Field(default_factory=dict)
    enabled: bool = True


class BotSkillUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=40)
    trigger: str | None = Field(default=None, min_length=1, max_length=32)
    description: str | None = Field(default=None, max_length=240)
    skill_type: str | None = Field(default=None, max_length=24)
    config_json: dict[str, object] | None = None
    enabled: bool | None = None


class BotSkillTestIn(BaseModel):
    input_text: str = Field(default="测试一下这个技能", max_length=500)


class BotSkillTestOut(BaseModel):
    reply: str
    tokens: int


class FeishuWebhookQuickIn(BaseModel):
    webhook_url: str = Field(min_length=10, max_length=600)
    secret: str = Field(default="", max_length=200)
    auto_sync_events: bool = True
    send_test: bool = True


class FeishuWebhookQuickOut(BaseModel):
    ok: bool
    tested: bool
    test_message: str
    skill: BotSkillPublic


class FeishuBitableQuickIn(BaseModel):
    bitable_url: str = Field(min_length=6, max_length=1000)
    personal_base_token: str = Field(default="", max_length=300)
    table_id: str = Field(default="", max_length=120)
    text_field: str = Field(default="", max_length=120)
    auto_sync_events: bool = True


class FeishuBitableQuickOut(BaseModel):
    ok: bool
    app_token: str
    table_id: str
    text_field: str
    skills: list[BotSkillPublic]


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    scopes: list[str] = Field(default_factory=lambda: ["read", "write", "feishu"])


class ApiKeyPublic(BaseModel):
    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: list[str]
    last_used_at: datetime | None
    created_at: datetime


class ApiKeyCreated(ApiKeyPublic):
    api_key: str


def _to_skill_public(skill: CommunityBotSkill, *, is_admin: bool) -> BotSkillPublic:
    return BotSkillPublic(
        id=skill.id,
        community_id=skill.community_id,
        name=skill.name,
        trigger=skill.trigger,
        description=skill.description,
        skill_type=skill.skill_type,
        config_json=mask_skill_config(skill.config_json) if is_admin else {},
        enabled=skill.enabled,
        created_at=skill.created_at,
        updated_at=skill.updated_at,
    )


def _require_community_member(
    session: SessionDep, community_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[Community, bool]:
    community = session.get(Community, community_id)
    if (
        community is None
        or community.status != "ACTIVE"
        or not active_membership_for(session, community_id, user_id)
    ):
        raise HTTPException(
            status_code=404,
            detail={"code": "COMMUNITY_NOT_FOUND", "message": "找不到该群聊"},
        )
    return community, can_manage_community(session, community, user_id)


def _require_community_admin(
    session: SessionDep, community_id: uuid.UUID, user_id: uuid.UUID
) -> Community:
    community, is_admin = _require_community_member(session, community_id, user_id)
    if not is_admin:
        raise HTTPException(
            status_code=403,
            detail={"code": "NOT_ADMIN", "message": "只有群主或管理员可以配置群机器人技能"},
        )
    return community


@router.get(
    "/communities/{community_id}/skills", response_model=BotSkillsListPublic
)
def list_community_skills(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> BotSkillsListPublic:
    _, is_admin = _require_community_member(session, community_id, current_user.id)
    q = select(CommunityBotSkill).where(CommunityBotSkill.community_id == community_id)
    if not is_admin:
        q = q.where(col(CommunityBotSkill.enabled).is_(True))
    rows = session.exec(
        q.order_by(col(CommunityBotSkill.created_at), col(CommunityBotSkill.id))
    ).all()
    return BotSkillsListPublic(
        can_manage=is_admin,
        items=[_to_skill_public(s, is_admin=is_admin) for s in rows],
        presets=SKILL_PRESETS if is_admin else [],
    )


@router.post(
    "/communities/{community_id}/skills",
    response_model=BotSkillPublic,
    status_code=status.HTTP_201_CREATED,
)
def create_community_skill(
    community_id: uuid.UUID,
    data: BotSkillCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> BotSkillPublic:
    _require_community_admin(session, community_id, current_user.id)
    existing_all = session.exec(
        select(CommunityBotSkill).where(CommunityBotSkill.community_id == community_id)
    ).all()
    if len(existing_all) >= MAX_SKILLS_PER_COMMUNITY:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "SKILL_LIMIT_REACHED",
                "message": f"每个群最多配置 {MAX_SKILLS_PER_COMMUNITY} 个自定义技能",
            },
        )
    try:
        trig = normalize_trigger(data.trigger)
        cfg = merge_skill_config(data.skill_type, data.config_json)
    except SkillConfigError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "SKILL_INVALID", "message": str(exc)}
        )
    if any(s.trigger.casefold() == trig.casefold() for s in existing_all):
        raise HTTPException(
            status_code=409,
            detail={"code": "SKILL_TRIGGER_TAKEN", "message": f"触发词「{trig}」已存在"},
        )
    texts_to_check = [data.name, trig, data.description]
    if isinstance(cfg.get("prompt"), str):
        texts_to_check.append(str(cfg["prompt"]))
    check_texts(session, texts_to_check, kind="bot_skill", user_id=current_user.id)

    skill = CommunityBotSkill(
        community_id=community_id,
        name=data.name.strip(),
        trigger=trig,
        description=data.description.strip(),
        skill_type=data.skill_type,
        config_json=cfg,
        enabled=data.enabled,
        created_by=current_user.id,
    )
    session.add(skill)
    session.commit()
    session.refresh(skill)
    return _to_skill_public(skill, is_admin=True)


@router.patch(
    "/communities/{community_id}/skills/{skill_id}",
    response_model=BotSkillPublic,
)
def update_community_skill(
    community_id: uuid.UUID,
    skill_id: uuid.UUID,
    data: BotSkillUpdate,
    session: SessionDep,
    current_user: CurrentUser,
) -> BotSkillPublic:
    _require_community_admin(session, community_id, current_user.id)
    skill = session.get(CommunityBotSkill, skill_id)
    if skill is None or skill.community_id != community_id:
        raise HTTPException(
            status_code=404, detail={"code": "SKILL_NOT_FOUND", "message": "技能不存在"}
        )
    new_type = data.skill_type or skill.skill_type
    try:
        if data.trigger is not None:
            trig = normalize_trigger(data.trigger)
            clash = session.exec(
                select(CommunityBotSkill).where(
                    CommunityBotSkill.community_id == community_id,
                    CommunityBotSkill.id != skill.id,
                )
            ).all()
            if any(s.trigger.casefold() == trig.casefold() for s in clash):
                raise HTTPException(
                    status_code=409,
                    detail={
                        "code": "SKILL_TRIGGER_TAKEN",
                        "message": f"触发词「{trig}」已存在",
                    },
                )
            skill.trigger = trig
        if data.config_json is not None or data.skill_type is not None:
            skill.config_json = merge_skill_config(
                new_type, data.config_json or {}, previous=skill.config_json
            )
            skill.skill_type = new_type
    except SkillConfigError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "SKILL_INVALID", "message": str(exc)}
        )
    if data.name is not None:
        skill.name = data.name.strip()
    if data.description is not None:
        skill.description = data.description.strip()
    if data.enabled is not None:
        skill.enabled = data.enabled
    texts_to_check = [skill.name, skill.trigger, skill.description]
    if isinstance(skill.config_json.get("prompt"), str):
        texts_to_check.append(str(skill.config_json["prompt"]))
    check_texts(session, texts_to_check, kind="bot_skill", user_id=current_user.id)

    skill.updated_at = utc_now()
    session.add(skill)
    session.commit()
    session.refresh(skill)
    return _to_skill_public(skill, is_admin=True)


@router.delete(
    "/communities/{community_id}/skills/{skill_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_community_skill(
    community_id: uuid.UUID,
    skill_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> None:
    _require_community_admin(session, community_id, current_user.id)
    skill = session.get(CommunityBotSkill, skill_id)
    if skill is None or skill.community_id != community_id:
        raise HTTPException(
            status_code=404, detail={"code": "SKILL_NOT_FOUND", "message": "技能不存在"}
        )
    session.delete(skill)
    session.commit()


@router.post(
    "/communities/{community_id}/skills/{skill_id}:test",
    response_model=BotSkillTestOut,
)
def test_community_skill(
    community_id: uuid.UUID,
    skill_id: uuid.UUID,
    data: BotSkillTestIn,
    session: SessionDep,
    current_user: CurrentUser,
) -> BotSkillTestOut:
    community = _require_community_admin(session, community_id, current_user.id)
    skill = session.get(CommunityBotSkill, skill_id)
    if skill is None or skill.community_id != community_id:
        raise HTTPException(
            status_code=404, detail={"code": "SKILL_NOT_FOUND", "message": "技能不存在"}
        )
    sender = (current_user.full_name or "").strip() or "管理员"
    reply, tokens = execute_skill(
        skill,
        ask=data.input_text,
        sender_name=sender,
        community=community,
        context=[],
    )
    return BotSkillTestOut(reply=reply, tokens=tokens)


# ---- 1-Click Outbound Feishu Quick-Connect (Tiros -> Feishu) -----------------


@router.post(
    "/communities/{community_id}/feishu/webhook",
    response_model=FeishuWebhookQuickOut,
)
def quick_connect_feishu_webhook(
    community_id: uuid.UUID,
    data: FeishuWebhookQuickIn,
    session: SessionDep,
    current_user: CurrentUser,
) -> FeishuWebhookQuickOut:
    """One-step outbound Feishu Custom Bot setup: upserts the ``飞书同步`` skill,
    configures automatic member/card pushes, and optionally sends a live ping."""
    community = _require_community_admin(session, community_id, current_user.id)
    existing_all = session.exec(
        select(CommunityBotSkill).where(CommunityBotSkill.community_id == community_id)
    ).all()
    target = next(
        (
            s
            for s in existing_all
            if s.skill_type == "FEISHU_WEBHOOK" or s.trigger == "飞书同步"
        ),
        None,
    )
    if target is None and len(existing_all) >= MAX_SKILLS_PER_COMMUNITY:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "SKILL_LIMIT_REACHED",
                "message": f"每个群最多配置 {MAX_SKILLS_PER_COMMUNITY} 个自定义技能",
            },
        )
    incoming_cfg: dict[str, object] = {
        "webhook_url": data.webhook_url.strip(),
        "secret": data.secret.strip(),
        "title_prefix": "Tiros 社群同步",
        "auto_sync_events": data.auto_sync_events,
    }
    try:
        cfg = merge_skill_config(
            "FEISHU_WEBHOOK",
            incoming_cfg,
            previous=target.config_json if target else None,
        )
    except SkillConfigError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "SKILL_INVALID", "message": str(exc)}
        )

    if target is None:
        target = CommunityBotSkill(
            community_id=community_id,
            name="同步到飞书群",
            trigger="飞书同步",
            description="在群里发「@Tiro 飞书同步 内容」或自动将新成员与供需名片推送到飞书群",
            skill_type="FEISHU_WEBHOOK",
            config_json=cfg,
            enabled=True,
            created_by=current_user.id,
        )
    else:
        target.skill_type = "FEISHU_WEBHOOK"
        target.config_json = cfg
        target.enabled = True
        target.updated_at = utc_now()
    session.add(target)
    session.commit()
    session.refresh(target)

    tested = False
    test_msg = "已保存飞书群机器人配置"
    if data.send_test:
        auto_note = (
            "（已开启新成员入群与供需名片自动同步）"
            if data.auto_sync_events
            else ""
        )
        ok, info = send_feishu_webhook_text(
            cfg,
            f"✅ Tiros 群「{community.name}」已成功直连本飞书群！{auto_note}\n"
            f"在 Tiros 群内发送「@Tiro {target.trigger} 内容」即可主动推送到这里。",
        )
        tested = ok
        test_msg = "已连接并成功向飞书群发送测试消息 ✅" if ok else f"配置已保存，但测试推送未通过：{info}"

    return FeishuWebhookQuickOut(
        ok=True,
        tested=tested,
        test_message=test_msg,
        skill=_to_skill_public(target, is_admin=True),
    )


@router.post(
    "/communities/{community_id}/feishu/bitable",
    response_model=FeishuBitableQuickOut,
)
def quick_connect_feishu_bitable(
    community_id: uuid.UUID,
    data: FeishuBitableQuickIn,
    session: SessionDep,
    current_user: CurrentUser,
) -> FeishuBitableQuickOut:
    """One-step outbound Feishu Bitable setup: parses a pasted Feishu Base URL,
    auto-detects the first text column, and provisions BOTH ``@Tiro 登记``
    (WRITE) and ``@Tiro 查库`` (READ) skills."""
    _require_community_admin(session, community_id, current_user.id)
    existing_all = list(
        session.exec(
            select(CommunityBotSkill).where(
                CommunityBotSkill.community_id == community_id
            )
        ).all()
    )
    write_skill = next((s for s in existing_all if s.trigger == "登记"), None)
    read_skill = next((s for s in existing_all if s.trigger == "查库"), None)
    needed_slots = (0 if write_skill else 1) + (0 if read_skill else 1)
    if len(existing_all) + needed_slots > MAX_SKILLS_PER_COMMUNITY:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "SKILL_LIMIT_REACHED",
                "message": f"每个群最多配置 {MAX_SKILLS_PER_COMMUNITY} 个自定义技能",
            },
        )

    base_incoming: dict[str, object] = {
        "mode": "WRITE",
        "bitable_url": data.bitable_url.strip(),
        "personal_base_token": data.personal_base_token.strip(),
        "table_id": data.table_id.strip(),
        "text_field": data.text_field.strip(),
        "auto_sync_events": data.auto_sync_events,
    }
    try:
        write_cfg = merge_skill_config(
            "FEISHU_BITABLE",
            base_incoming,
            previous=write_skill.config_json if write_skill else None,
        )
    except SkillConfigError as exc:
        raise HTTPException(
            status_code=422, detail={"code": "SKILL_INVALID", "message": str(exc)}
        )

    resolved_field = detect_bitable_text_field(
        write_cfg, preferred=data.text_field.strip()
    )
    write_cfg["text_field"] = resolved_field
    read_cfg = {**write_cfg, "mode": "READ", "auto_sync_events": False}

    if write_skill is None:
        write_skill = CommunityBotSkill(
            community_id=community_id,
            name="登记到飞书多维表格",
            trigger="登记",
            description="群成员发「@Tiro 登记 内容」或生成名片时直接写入飞书多维表格",
            skill_type="FEISHU_BITABLE",
            config_json=write_cfg,
            enabled=True,
            created_by=current_user.id,
        )
    else:
        write_skill.skill_type = "FEISHU_BITABLE"
        write_skill.config_json = write_cfg
        write_skill.enabled = True
        write_skill.updated_at = utc_now()
    session.add(write_skill)

    if read_skill is None:
        read_skill = CommunityBotSkill(
            community_id=community_id,
            name="查询飞书多维表格",
            trigger="查库",
            description="群成员发「@Tiro 查库 关键词」检索飞书多维表格并由 AI 总结回答",
            skill_type="FEISHU_BITABLE",
            config_json=read_cfg,
            enabled=True,
            created_by=current_user.id,
        )
    else:
        read_skill.skill_type = "FEISHU_BITABLE"
        read_skill.config_json = read_cfg
        read_skill.enabled = True
        read_skill.updated_at = utc_now()
    session.add(read_skill)

    session.commit()
    session.refresh(write_skill)
    session.refresh(read_skill)

    return FeishuBitableQuickOut(
        ok=True,
        app_token=str(write_cfg.get("app_token") or ""),
        table_id=str(write_cfg.get("table_id") or ""),
        text_field=resolved_field,
        skills=[
            _to_skill_public(write_skill, is_admin=True),
            _to_skill_public(read_skill, is_admin=True),
        ],
    )


# ---- Scoped Open API Keys ----------------------------------------------------


@router.get("/integrations/api-keys", response_model=list[ApiKeyPublic])
def list_my_api_keys(
    session: SessionDep, current_user: CurrentUser
) -> list[ApiKeyPublic]:
    rows = session.exec(
        select(UserApiKey)
        .where(
            UserApiKey.user_id == current_user.id,
            col(UserApiKey.revoked_at).is_(None),
        )
        .order_by(col(UserApiKey.created_at).desc())
    ).all()
    return [
        ApiKeyPublic(
            id=r.id,
            name=r.name,
            key_prefix=r.key_prefix,
            scopes=list(r.scopes or []),
            last_used_at=r.last_used_at,
            created_at=r.created_at,
        )
        for r in rows
    ]


@router.post(
    "/integrations/api-keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
)
def create_my_api_key(
    data: ApiKeyCreate, session: SessionDep, current_user: CurrentUser
) -> ApiKeyCreated:
    active_count = len(
        session.exec(
            select(UserApiKey.id).where(
                UserApiKey.user_id == current_user.id,
                col(UserApiKey.revoked_at).is_(None),
            )
        ).all()
    )
    if active_count >= 10:
        raise HTTPException(
            status_code=400,
            detail={"code": "API_KEY_LIMIT", "message": "最多同时保留 10 个有效 API Key"},
        )
    scopes = [s for s in dict.fromkeys(data.scopes) if s in API_KEY_SCOPES]
    if not scopes:
        scopes = ["read"]
    raw_secret = f"{API_KEY_PREFIX}{secrets.token_urlsafe(24)}"
    digest = hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()
    record = UserApiKey(
        user_id=current_user.id,
        name=data.name.strip(),
        key_prefix=f"{raw_secret[:15]}...",
        key_hash=digest,
        scopes=scopes,
    )
    session.add(record)
    session.commit()
    session.refresh(record)
    return ApiKeyCreated(
        id=record.id,
        name=record.name,
        key_prefix=record.key_prefix,
        scopes=list(record.scopes or []),
        last_used_at=record.last_used_at,
        created_at=record.created_at,
        api_key=raw_secret,
    )


@router.delete(
    "/integrations/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT
)
def revoke_my_api_key(
    key_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> None:
    record = session.get(UserApiKey, key_id)
    if record is None or record.user_id != current_user.id:
        raise HTTPException(
            status_code=404, detail={"code": "API_KEY_NOT_FOUND", "message": "密钥不存在"}
        )
    record.revoked_at = utc_now()
    session.add(record)
    session.commit()


# ---- Open Connectors (Feishu Bitable / External Database Sync) ---------------


@router.get("/open/communities/{community_id}/supply-demand")
def export_community_supply_demand(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> dict[str, Any]:
    """Structured JSON feed of a community's member supply-demand cards and
    collaboration posts — ready for Feishu Bitable / automation / DB ingestion
    via ``Authorization: Bearer tiros_sk_...`` or ``X-API-Key``."""
    community, _ = _require_community_member(session, community_id, current_user.id)
    member_ids = list(
        session.exec(
            select(CommunityMembership.user_id).where(
                CommunityMembership.community_id == community_id,
                CommunityMembership.status == "ACTIVE",
            )
        ).all()
    )
    public_pages = {
        p.user_id: p
        for p in session.exec(
            select(PublicProfile).where(
                col(PublicProfile.user_id).in_(member_ids),
                PublicProfile.visibility == "PUBLIC",
            )
        ).all()
    }
    tags_map: dict[uuid.UUID, list[str]] = {}
    if public_pages:
        for t in session.exec(
            select(PublicProfileTag).where(
                col(PublicProfileTag.user_id).in_(list(public_pages))
            )
        ).all():
            tags_map.setdefault(t.user_id, []).append(t.text)
    personas = {
        p.owner_id: p
        for p in session.exec(
            select(Profile).where(
                col(Profile.owner_id).in_(list(public_pages)),
                Profile.cards_visibility == "PUBLIC",
            )
        ).all()
    }
    members_out: list[dict[str, Any]] = []
    for uid, page in public_pages.items():
        persona = personas.get(uid)
        cards = cards_of(persona).model_dump(mode="json") if persona else None
        members_out.append(
            {
                "user_id": str(uid),
                "handle": page.handle,
                "display_name": page.display_name,
                "headline": page.headline,
                "bio": page.bio,
                "institution": page.institution,
                "tags": tags_map.get(uid, []),
                "supply_demand_cards": cards,
            }
        )

    # Include community channel posts (and member public supply-demand posts)
    org_channel = session.exec(
        select(Channel).where(Channel.community_id == community_id)
    ).first()
    post_stmt = visible_posts(session, current_user)
    if org_channel is not None:
        post_stmt = post_stmt.where(Post.channel_id == org_channel.id)
    else:
        post_stmt = post_stmt.where(col(Post.author_id).in_(member_ids))
    posts_out: list[dict[str, Any]] = []
    for post in session.exec(
        post_stmt.order_by(col(Post.created_at).desc()).limit(100)
    ).all():
        sd = post_supply_demand_view(post.body, post.content_json)
        if not sd and org_channel is None:
            continue
        author_page = public_pages.get(post.author_id)
        posts_out.append(
            {
                "post_id": str(post.id),
                "author_id": str(post.author_id),
                "author_name": author_page.display_name if author_page else "成员",
                "author_handle": author_page.handle if author_page else None,
                "body": post.body,
                "supply_demand": sd,
                "created_at": post.created_at.isoformat(),
            }
        )

    return {
        "community_id": str(community.id),
        "community_name": community.name,
        "member_cards_count": len(members_out),
        "member_cards": members_out,
        "supply_demand_posts_count": len(posts_out),
        "supply_demand_posts": posts_out,
    }


@router.post("/open/feishu/events")
def feishu_event_callback(payload: dict[str, Any]) -> dict[str, Any]:
    """Official Feishu Open Platform Event Subscription endpoint.

    Handles Feishu ``url_verification`` challenge handshake immediately so a
    Feishu self-built app can bind to ``https://tiro.tryalook.cn/api/v1/open/feishu/events``.
    """
    if payload.get("type") == "url_verification" or "challenge" in payload:
        return {"challenge": str(payload.get("challenge") or "")}
    return {"ok": True}
