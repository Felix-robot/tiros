import uuid
from typing import Literal, NoReturn, cast

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, status
from sqlalchemy import or_, tuple_
from sqlmodel import col, select

from app.agent.models import Offer, OutboxEvent, utc_now
from app.agent.quota import check_daily_quota
from app.api.deps import CurrentUser, SessionDep
from app.community.brief import (
    apply_summary,
    draft_brief,
    preview_fields,
    read_brief,
    update_brief,
)
from app.community.invite_codes import (
    ClientFingerprint,
    current_invite_code,
    invite_code_history,
    join_url,
    join_with_code,
    preview_code,
    revoke_current_code,
)
from app.community.models import (
    Community,
    CommunityInvite,
    CommunityMemberSetting,
    CommunityMembership,
)
from app.community.policy import active_membership_for
from app.community.profiles import (
    get_my_projection,
    member_projection_public,
    publish_my_projection,
    revoke_my_projection,
    upsert_my_projection,
)
from app.community.schemas import (
    CommunityBriefApplySummary,
    CommunityBriefDraft,
    CommunityBriefDraftRequest,
    CommunityBriefPublic,
    CommunityBriefUpdate,
    CommunityCreate,
    CommunityDirectoryItem,
    CommunityDirectoryPage,
    CommunityInviteCreate,
    CommunityInviteCreated,
    CommunityInvitePreview,
    CommunityInvitePublic,
    CommunityJoinRequestPublic,
    CommunityMemberProjectionPublic,
    CommunityMemberSettingPublic,
    CommunityMemberSettingUpdate,
    CommunityMembershipPublic,
    CommunityMembershipRoleUpdate,
    CommunityProfileProjectionPublic,
    CommunityProfileProjectionUpsert,
    CommunityPublic,
    CommunityUpdate,
    InviteCodeHistoryItem,
    InviteCodeJoinResult,
    InviteCodePreview,
    InviteCodePublic,
    JoinPolicy,
)
from app.community.service import (
    CommunityError,
    archive_community,
    ban_member,
    community_for_member,
    create_community,
    create_invite,
    decide_join_request,
    get_member_setting,
    leave_community,
    list_communities,
    list_invites,
    list_join_requests,
    list_memberships,
    member_count,
    member_counts,
    preview_invite,
    redeem_invite,
    request_join,
    revoke_invite,
    update_community,
    update_member_role,
    update_member_setting,
)
from app.content.profiles import PublicProfile
from app.content.service import hidden_author_ids
from app.core.ai_label import AI_GENERATED
from app.core.config import settings
from app.core.ratelimit import client_ip, rate_limit
from app.marketplace.schemas import (
    OfferCreate,
    OfferPublic,
    RequestCreate,
    RequestPublic,
)
from app.marketplace.service import (
    DomainError,
    create_offer,
    create_request,
    record_request_version,
)
from app.messaging.service import (
    community_last_seq,
    community_last_seqs,
    community_unread_count,
    community_unread_counts,
)
from app.models import User

router = APIRouter(tags=["communities"])


def fail(error: CommunityError) -> NoReturn:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    )


def require_idempotency(value: str | None) -> str:
    if not value or len(value) > 128:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "IDEMPOTENCY_KEY_REQUIRED",
                "message": "A valid Idempotency-Key header is required",
            },
        )
    return value


def expected_version(value: str | None, *, required: bool = True) -> int | None:
    if value is None:
        if not required:
            return None
        raise HTTPException(
            status_code=428,
            detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"},
        )
    raw = value.strip().removeprefix("W/").strip('"')
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_ETAG", "message": "If-Match must be a version"},
        )


def community_public(session: SessionDep, community: Community, user_id: uuid.UUID) -> CommunityPublic:
    community_id = community.id
    values = community.model_dump()
    setting = session.exec(select(CommunityMemberSetting).where(
        CommunityMemberSetting.community_id == community_id,
        CommunityMemberSetting.user_id == user_id,
    )).first()
    membership = active_membership_for(session, community_id, user_id)
    assert membership is not None
    return CommunityPublic(
        **values, member_count=member_count(session, community_id),
        my_alias=setting.alias if setting else "",
        my_pinned=setting.pinned if setting else False,
        my_mute_mode=cast(Literal["NONE", "IMPORTANT", "SILENT"], setting.mute_mode) if setting else "NONE",
        my_hidden=setting.hidden if setting else False,
        my_role=cast(Literal["OWNER", "MODERATOR", "MEMBER"], membership.role),
        # 产品设计：所有成员都能查看并转发邀请码；只有打开 V6 邀请权限时才按策略限制。
        my_can_invite=(
            not settings.COMMUNITY_INVITE_POLICY_ENABLED
            or membership.role in {"OWNER", "MODERATOR"}
            or community.invite_policy == "ALL"
        ),
        my_unread_count=community_unread_count(session, community=community, user_id=user_id),
        last_message_seq=community_last_seq(session, community_id),
    )


@router.post(
    "/communities", response_model=CommunityPublic, status_code=status.HTTP_201_CREATED
)
def post_community(
    payload: CommunityCreate, session: SessionDep, current_user: CurrentUser
) -> CommunityPublic:
    try:
        community = create_community(session, owner_id=current_user.id, data=payload)
    except CommunityError as error:
        fail(error)
    return community_public(session, community, current_user.id)


def community_publics(
    session: SessionDep, communities: list[Community], user_id: uuid.UUID
) -> list[CommunityPublic]:
    """community_public for many communities with a fixed number of queries
    (memberships, settings, member counts, last seqs, blocks x2, unread)."""
    ids = [community.id for community in communities]
    if not ids:
        return []
    memberships = {m.community_id: m for m in session.exec(select(CommunityMembership).where(
        col(CommunityMembership.community_id).in_(ids),
        CommunityMembership.user_id == user_id,
        CommunityMembership.status == "ACTIVE",
    )).all()}
    member_settings = {s.community_id: s for s in session.exec(select(CommunityMemberSetting).where(
        col(CommunityMemberSetting.community_id).in_(ids),
        CommunityMemberSetting.user_id == user_id,
    )).all()}
    counts = member_counts(session, ids)
    last_seqs = community_last_seqs(session, ids)
    unread = community_unread_counts(session, community_ids=ids, user_id=user_id)
    result: list[CommunityPublic] = []
    for community in communities:
        membership = memberships[community.id]
        setting = member_settings.get(community.id)
        result.append(CommunityPublic(
            **community.model_dump(), member_count=counts.get(community.id, 0),
            my_alias=setting.alias if setting else "",
            my_pinned=setting.pinned if setting else False,
            my_mute_mode=cast(Literal["NONE", "IMPORTANT", "SILENT"], setting.mute_mode) if setting else "NONE",
            my_hidden=setting.hidden if setting else False,
            my_role=cast(Literal["OWNER", "MODERATOR", "MEMBER"], membership.role),
            my_can_invite=(
                not settings.COMMUNITY_INVITE_POLICY_ENABLED
                or membership.role in {"OWNER", "MODERATOR"}
                or community.invite_policy == "ALL"
            ),
            my_unread_count=unread.get(community.id, 0),
            last_message_seq=last_seqs.get(community.id, 0),
        ))
    return result


@router.get("/communities", response_model=list[CommunityPublic])
def get_communities(
    session: SessionDep, current_user: CurrentUser, include_archived: bool = False
) -> list[CommunityPublic]:
    communities = list_communities(
        session, user_id=current_user.id, include_archived=include_archived
    )
    return community_publics(session, communities, current_user.id)


@router.get("/communities/{community_id}", response_model=CommunityPublic)
def get_community(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> CommunityPublic:
    try:
        community = community_for_member(
            session, community_id=community_id, user_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    return community_public(session, community, current_user.id)


@router.get("/communities/{community_id}/settings/me", response_model=CommunityMemberSettingPublic)
def get_my_community_setting(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> CommunityMemberSettingPublic:
    try:
        setting = get_member_setting(session, community_id=community_id, user_id=current_user.id)
    except CommunityError as error:
        fail(error)
    if setting is None:
        return CommunityMemberSettingPublic(community_id=community_id, user_id=current_user.id,
            alias="", nickname="", pinned=False, mute_mode="NONE", hidden=False, version=0)
    return CommunityMemberSettingPublic.model_validate(setting.model_dump())


@router.patch("/communities/{community_id}/settings/me", response_model=CommunityMemberSettingPublic)
def patch_my_community_setting(
    community_id: uuid.UUID, payload: CommunityMemberSettingUpdate,
    session: SessionDep, current_user: CurrentUser,
    if_match: str | None = Header(default=None),
) -> CommunityMemberSettingPublic:
    version = expected_version(if_match)
    assert version is not None
    try:
        setting = update_member_setting(session, community_id=community_id, user_id=current_user.id,
                                        version=version, data=payload)
    except CommunityError as error:
        fail(error)
    return CommunityMemberSettingPublic.model_validate(setting.model_dump())


@router.patch("/communities/{community_id}", response_model=CommunityPublic)
def patch_community(
    community_id: uuid.UUID, payload: CommunityUpdate, session: SessionDep,
    current_user: CurrentUser, if_match: str | None = Header(default=None),
) -> CommunityPublic:
    version = expected_version(if_match)
    assert version is not None
    try:
        community = update_community(
            session, community_id=community_id, actor_id=current_user.id,
            version=version, data=payload,
        )
    except CommunityError as error:
        fail(error)
    return community_public(session, community, current_user.id)


@router.post("/communities/{community_id}:archive", response_model=CommunityPublic)
def post_archive_community(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> CommunityPublic:
    try:
        community = archive_community(
            session, community_id=community_id, actor_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    return community_public(session, community, current_user.id)


@router.post(
    "/communities/{community_id}/invites",
    response_model=CommunityInviteCreated,
    status_code=status.HTTP_201_CREATED,
)
def post_community_invite(
    community_id: uuid.UUID,
    payload: CommunityInviteCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> CommunityInviteCreated:
    try:
        invite, token = create_invite(
            session,
            community_id=community_id,
            actor_id=current_user.id,
            data=payload,
        )
    except CommunityError as error:
        fail(error)
    return CommunityInviteCreated(**invite.model_dump(), token=token)


@router.get(
    "/communities/{community_id}/invites",
    response_model=list[CommunityInvitePublic],
)
def get_community_invites(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> list[CommunityInvitePublic]:
    try:
        invites = list_invites(
            session, community_id=community_id, actor_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    return [CommunityInvitePublic(**invite.model_dump()) for invite in invites]


@router.post(
    "/communities/{community_id}/invites/{invite_id}:revoke",
    response_model=CommunityInvitePublic,
)
def post_revoke_community_invite(
    community_id: uuid.UUID,
    invite_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> CommunityInvitePublic:
    try:
        invite = revoke_invite(
            session,
            community_id=community_id,
            invite_id=invite_id,
            actor_id=current_user.id,
        )
    except CommunityError as error:
        fail(error)
    return CommunityInvitePublic(**invite.model_dump())


@router.get("/community-invites/{token}/preview", response_model=CommunityInvitePreview)
def get_invite_preview(token: str, session: SessionDep) -> CommunityInvitePreview:
    try:
        invite, community = preview_invite(session, token)
    except CommunityError as error:
        fail(error)
    return CommunityInvitePreview(
        community_id=community.id,
        community_name=community.name,
        community_description=community.description,
        join_policy=cast(JoinPolicy, community.join_policy),
        expires_at=invite.expires_at,
    )


@router.post("/community-invites/{token}:request", response_model=CommunityJoinRequestPublic)
def post_join_request(
    token: str, session: SessionDep, current_user: CurrentUser,
) -> CommunityJoinRequestPublic:
    try:
        request = request_join(session, raw_token=token, user=current_user)
    except CommunityError as error:
        fail(error)
    return CommunityJoinRequestPublic(**request.model_dump())


@router.get("/communities/{community_id}/join-requests", response_model=list[CommunityJoinRequestPublic])
def get_join_requests(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> list[CommunityJoinRequestPublic]:
    try:
        requests = list_join_requests(
            session, community_id=community_id, actor_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    return [CommunityJoinRequestPublic(**request.model_dump()) for request in requests]


@router.post("/join-requests/{request_id}:approve", response_model=CommunityJoinRequestPublic)
def post_approve_join_request(
    request_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
    if_match: str | None = Header(default=None),
) -> CommunityJoinRequestPublic:
    version = expected_version(if_match)
    assert version is not None
    try:
        request = decide_join_request(
            session, request_id=request_id, actor_id=current_user.id,
            version=version, approve=True,
        )
    except CommunityError as error:
        fail(error)
    return CommunityJoinRequestPublic(**request.model_dump())


@router.post("/join-requests/{request_id}:reject", response_model=CommunityJoinRequestPublic)
def post_reject_join_request(
    request_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
    if_match: str | None = Header(default=None),
) -> CommunityJoinRequestPublic:
    version = expected_version(if_match)
    assert version is not None
    try:
        request = decide_join_request(
            session, request_id=request_id, actor_id=current_user.id,
            version=version, approve=False,
        )
    except CommunityError as error:
        fail(error)
    return CommunityJoinRequestPublic(**request.model_dump())


@router.post(
    "/community-invites/{token}:redeem", response_model=CommunityMembershipPublic
)
def post_redeem_invite(
    token: str,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> CommunityMembershipPublic:
    try:
        membership = redeem_invite(
            session,
            raw_token=token,
            user=current_user,
            idempotency_key=require_idempotency(idempotency_key),
        )
    except CommunityError as error:
        fail(error)
    return CommunityMembershipPublic(**membership.model_dump())


@router.get(
    "/communities/{community_id}/members",
    response_model=list[CommunityMembershipPublic],
)
def get_community_members(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> list[CommunityMembershipPublic]:
    try:
        memberships = list_memberships(
            session, community_id=community_id, actor_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    actor = active_membership_for(session, community_id, current_user.id)
    assert actor is not None
    if actor.role not in {"OWNER", "MODERATOR"}:
        hidden = hidden_author_ids(session, current_user.id)
        memberships = [item for item in memberships
                       if item.status == "ACTIVE" and item.user_id not in hidden]
    return [
        CommunityMembershipPublic(**membership.model_dump())
        for membership in memberships
    ]


@router.get("/communities/{community_id}/directory", response_model=CommunityDirectoryPage)
def get_community_directory(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
    q: str | None = Query(default=None, min_length=1, max_length=80),
    cursor: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
) -> CommunityDirectoryPage:
    try:
        community_for_member(session, community_id=community_id, user_id=current_user.id)
    except CommunityError as error:
        fail(error)
    hidden = hidden_author_ids(session, current_user.id)
    statement = select(
        CommunityMembership, CommunityMemberSetting, PublicProfile, User.full_name
    ).join(User, col(User.id) == col(CommunityMembership.user_id)).outerjoin(
        CommunityMemberSetting,
        (col(CommunityMemberSetting.community_id) == col(CommunityMembership.community_id)) &
        (col(CommunityMemberSetting.user_id) == col(CommunityMembership.user_id)),
    ).outerjoin(
        PublicProfile,
        (col(PublicProfile.user_id) == col(CommunityMembership.user_id)) &
        (col(PublicProfile.visibility) == "PUBLIC"),
    ).where(
        CommunityMembership.community_id == community_id,
        CommunityMembership.status == "ACTIVE",
        col(CommunityMembership.user_id).not_in(hidden),
    )
    if q:
        pattern = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        statement = statement.where(or_(
            col(CommunityMemberSetting.nickname).ilike(pattern, escape="\\"),
            col(PublicProfile.display_name).ilike(pattern, escape="\\"),
            col(PublicProfile.handle).ilike(pattern, escape="\\"),
            col(User.full_name).ilike(pattern, escape="\\"),
        ))
    if cursor:
        anchor = session.exec(statement.where(CommunityMembership.id == cursor)).first()
        if anchor is None:
            raise HTTPException(status_code=404, detail={
                "code": "DIRECTORY_CURSOR_NOT_FOUND", "message": "Directory cursor not found",
            })
        statement = statement.where(tuple_(col(CommunityMembership.created_at), col(CommunityMembership.id)) >
                                    (anchor[0].created_at, anchor[0].id))
    rows = session.exec(statement.order_by(col(CommunityMembership.created_at),
                                           col(CommunityMembership.id)).limit(limit + 1)).all()
    items = []
    for membership, setting, profile, full_name in rows[:limit]:
        # 群昵称 > 公开主页名 > 注册时填的名字（群成员之间本来就互相可见）
        name = (
            (setting.nickname if setting else "")
            or (profile.display_name if profile else "")
            or (full_name or "")
        )
        items.append(CommunityDirectoryItem(
            user_id=membership.user_id,
            role=cast(Literal["OWNER", "MODERATOR", "MEMBER"], membership.role),
            display_name=name or f"成员 {str(membership.user_id)[:8]}",
            handle=profile.handle if profile else None,
            avatar_media_id=profile.avatar_media_id if profile else None,
            joined_at=membership.joined_at,
            headline=(profile.headline or None) if profile else None,
            institution=(profile.institution or None) if profile else None,
        ))
    return CommunityDirectoryPage(items=items,
        next_cursor=rows[limit - 1][0].id if len(rows) > limit else None)


@router.get(
    "/communities/{community_id}/members/me",
    response_model=CommunityMembershipPublic,
)
def get_my_community_membership(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> CommunityMembershipPublic:
    try:
        memberships = list_memberships(
            session, community_id=community_id, actor_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    membership = next(item for item in memberships if item.user_id == current_user.id)
    return CommunityMembershipPublic(**membership.model_dump())


@router.patch(
    "/communities/{community_id}/members/{user_id}",
    response_model=CommunityMembershipPublic,
)
def patch_community_member(
    community_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: CommunityMembershipRoleUpdate,
    session: SessionDep,
    current_user: CurrentUser,
) -> CommunityMembershipPublic:
    try:
        membership = update_member_role(
            session,
            community_id=community_id,
            target_user_id=user_id,
            actor_id=current_user.id,
            role=payload.role,
        )
    except CommunityError as error:
        fail(error)
    return CommunityMembershipPublic(**membership.model_dump())


@router.post(
    "/communities/{community_id}/members/me:leave",
    response_model=CommunityMembershipPublic,
)
def post_leave_community(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> CommunityMembershipPublic:
    try:
        membership = leave_community(
            session, community_id=community_id, user_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    return CommunityMembershipPublic(**membership.model_dump())


@router.post(
    "/communities/{community_id}/members/{user_id}:ban",
    response_model=CommunityMembershipPublic,
)
def post_ban_community_member(
    community_id: uuid.UUID,
    user_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> CommunityMembershipPublic:
    try:
        membership = ban_member(
            session,
            community_id=community_id,
            target_user_id=user_id,
            actor_id=current_user.id,
        )
    except CommunityError as error:
        fail(error)
    return CommunityMembershipPublic(**membership.model_dump())


@router.get(
    "/communities/{community_id}/profile/me",
    response_model=CommunityProfileProjectionPublic,
)
def get_my_community_profile(
    community_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> CommunityProfileProjectionPublic:
    try:
        projection = get_my_projection(
            session, community_id=community_id, user_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    if not projection:
        raise HTTPException(
            status_code=404,
            detail={"code": "PROJECTION_NOT_FOUND", "message": "Projection not found"},
        )
    response.headers["ETag"] = f'"{projection.version}"'
    return CommunityProfileProjectionPublic(**projection.model_dump())


@router.put(
    "/communities/{community_id}/profile/me",
    response_model=CommunityProfileProjectionPublic,
)
def put_my_community_profile(
    community_id: uuid.UUID,
    payload: CommunityProfileProjectionUpsert,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> CommunityProfileProjectionPublic:
    try:
        projection = upsert_my_projection(
            session,
            community_id=community_id,
            user_id=current_user.id,
            data=payload,
            expected_version=expected_version(if_match, required=False),
        )
    except CommunityError as error:
        fail(error)
    response.headers["ETag"] = f'"{projection.version}"'
    return CommunityProfileProjectionPublic(**projection.model_dump())


@router.post(
    "/communities/{community_id}/profile/me:publish",
    response_model=CommunityProfileProjectionPublic,
)
def post_publish_my_community_profile(
    community_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> CommunityProfileProjectionPublic:
    version = expected_version(if_match)
    assert version is not None
    try:
        projection = publish_my_projection(
            session,
            community_id=community_id,
            user_id=current_user.id,
            expected_version=version,
        )
    except CommunityError as error:
        fail(error)
    response.headers["ETag"] = f'"{projection.version}"'
    return CommunityProfileProjectionPublic(**projection.model_dump())


@router.post(
    "/communities/{community_id}/profile/me:revoke",
    response_model=CommunityProfileProjectionPublic,
)
def post_revoke_my_community_profile(
    community_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> CommunityProfileProjectionPublic:
    version = expected_version(if_match)
    assert version is not None
    try:
        projection = revoke_my_projection(
            session,
            community_id=community_id,
            user_id=current_user.id,
            expected_version=version,
        )
    except CommunityError as error:
        fail(error)
    response.headers["ETag"] = f'"{projection.version}"'
    return CommunityProfileProjectionPublic(**projection.model_dump())


@router.get(
    "/communities/{community_id}/members/{user_id}/profile",
    response_model=CommunityMemberProjectionPublic,
)
def get_community_member_profile(
    community_id: uuid.UUID,
    user_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> CommunityMemberProjectionPublic:
    try:
        return member_projection_public(
            session,
            community_id=community_id,
            viewer_id=current_user.id,
            target_user_id=user_id,
        )
    except CommunityError as error:
        fail(error)


@router.post(
    "/communities/{community_id}/capabilities",
    response_model=OfferPublic,
    status_code=status.HTTP_201_CREATED,
)
def post_community_capability(
    community_id: uuid.UUID,
    payload: OfferCreate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> OfferPublic:
    source = "PROFILE_PROJECTION" if payload.projection_id else "MANUAL"
    scoped = payload.model_copy(
        update={
            "community_id": community_id,
            "kind": "CAPABILITY",
            "source": source,
            "visibility_scope": "COMMUNITY",
            "circle_ids": [],
        }
    )
    try:
        offer, created = create_offer(
            session,
            current_user.id,
            scoped,
            require_idempotency(idempotency_key),
        )
    except DomainError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        )
    response.status_code = 201 if created else 200
    response.headers["ETag"] = f'"{offer.version}"'
    return OfferPublic(**offer.model_dump())


@router.get(
    "/communities/{community_id}/capabilities", response_model=list[OfferPublic]
)
def get_my_community_capabilities(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> list[OfferPublic]:
    try:
        community_for_member(
            session, community_id=community_id, user_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    offers = session.exec(
        select(Offer)
        .where(
            Offer.community_id == community_id,
            Offer.owner_id == current_user.id,
            Offer.kind == "CAPABILITY",
        )
        .order_by(col(Offer.created_at).desc(), col(Offer.id))
    ).all()
    return [OfferPublic(**offer.model_dump()) for offer in offers]


@router.post(
    "/communities/{community_id}/people-searches",
    response_model=RequestPublic,
    status_code=status.HTTP_201_CREATED,
)
def post_people_search(
    community_id: uuid.UUID,
    payload: RequestCreate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> RequestPublic:
    scoped = payload.model_copy(
        update={
            "community_id": community_id,
            "request_type": "PERSON",
            "execution_scope": "PRIVATE_SEARCH",
            "intent_version": "intent-v2",
            "visibility_scope": "PRIVATE",
            "circle_ids": [],
        }
    )
    try:
        request, created = create_request(
            session,
            current_user.id,
            scoped,
            require_idempotency(idempotency_key),
        )
    except DomainError as error:
        raise HTTPException(
            status_code=error.status_code,
            detail={"code": error.code, "message": error.message},
        )
    if created:
        request.status = "OPEN"
        request.confirmed_at = utc_now()
        request.updated_at = utc_now()
        request.version += 1
        session.add(request)
        record_request_version(session, request, "PRIVATE_SEARCH_OPENED")
        session.add(
            OutboxEvent(
                aggregate_type="demand_request",
                aggregate_id=request.id,
                event_type="people_search.opened",
                payload={
                    "request_id": str(request.id),
                    "community_id": str(community_id),
                    "version": request.version,
                },
            )
        )
        session.commit()
        session.refresh(request)
    response.status_code = 201 if created else 200
    response.headers["ETag"] = f'"{request.version}"'
    return RequestPublic(**request.model_dump())


# --------------------------------------------------------------------------
# Tiros MVP invite codes (one current 6-character code per community)
# --------------------------------------------------------------------------


def client_fingerprint(request: Request, device_id: str | None) -> ClientFingerprint:
    """Identify the caller for invite-code throttling: the shared
    ``client_ip`` helper (private and proxy addresses count as unknown) plus
    the device id the app sends."""

    return ClientFingerprint(
        ip=client_ip(request), device_id=(device_id or "").strip() or None
    )


def invite_code_public(
    view_invite: CommunityInvite, *, can_revoke: bool
) -> InviteCodePublic:
    assert view_invite.code
    return InviteCodePublic(
        community_id=view_invite.community_id,
        code=view_invite.code,
        status=view_invite.status,
        used_count=view_invite.used_count,
        max_uses=view_invite.max_uses,
        expires_at=view_invite.expires_at,
        created_at=view_invite.created_at,
        join_url=join_url(view_invite.code),
        can_revoke=can_revoke,
    )


@router.get("/communities/{community_id}/invite-code", response_model=InviteCodePublic)
def get_current_invite_code(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> InviteCodePublic:
    """Every active member sees the current code and the QR link."""

    try:
        view = current_invite_code(
            session, community_id=community_id, viewer_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    return invite_code_public(view.invite, can_revoke=view.can_manage)


@router.post(
    "/communities/{community_id}/invite-code:revoke", response_model=InviteCodePublic
)
def post_revoke_invite_code(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> InviteCodePublic:
    """Owner/moderators revoke the current code; a new one is issued at once."""

    try:
        view = revoke_current_code(
            session, community_id=community_id, actor_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    return invite_code_public(view.invite, can_revoke=True)


@router.get(
    "/communities/{community_id}/invite-codes",
    response_model=list[InviteCodeHistoryItem],
)
def get_invite_code_history(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> list[InviteCodeHistoryItem]:
    try:
        invites = invite_code_history(
            session, community_id=community_id, actor_id=current_user.id
        )
    except CommunityError as error:
        fail(error)
    return [
        InviteCodeHistoryItem(
            code=invite.code or "",
            status=invite.status,  # type: ignore[arg-type]
            used_count=invite.used_count,
            max_uses=invite.max_uses,
            expires_at=invite.expires_at,
            created_at=invite.created_at,
            retired_at=invite.retired_at,
        )
        for invite in invites
    ]


@router.get("/invite-codes/{code}/preview", response_model=InviteCodePreview)
def get_invite_code_preview(
    code: str,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    device_id: str | None = Header(default=None, alias="X-Device-Id"),
) -> InviteCodePreview:
    """Join confirmation page. The QR link opens FRONTEND_HOST/join/<code>;
    the frontend sends unauthenticated users through login/registration and
    back to this page with the code kept (no re-typing)."""

    try:
        preview = preview_code(
            session,
            code,
            user_id=current_user.id,
            client=client_fingerprint(request, device_id),
        )
    except CommunityError as error:
        fail(error)
    brief_goal, brief_roles = preview_fields(session, preview.community.id)
    return InviteCodePreview(
        community_id=preview.community.id,
        community_name=preview.community.name,
        community_description=preview.community.description,
        owner_name=preview.owner_name,
        member_count=preview.member_count,
        max_members=preview.max_members,
        is_full=preview.is_full,
        expires_at=preview.invite.expires_at,
        already_member=preview.already_member,
        brief_goal=brief_goal,
        brief_roles_needed=brief_roles,
    )


@router.post("/invite-codes/{code}:join", response_model=InviteCodeJoinResult)
def post_join_with_invite_code(
    code: str,
    request: Request,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    device_id: str | None = Header(default=None, alias="X-Device-Id"),
) -> InviteCodeJoinResult:
    try:
        result = join_with_code(
            session,
            raw_code=code,
            user=current_user,
            idempotency_key=require_idempotency(idempotency_key),
            client=client_fingerprint(request, device_id),
        )
    except CommunityError as error:
        fail(error)
    name = result.community.name
    if result.status == "ALREADY_MEMBER":
        message = "你已在该群聊中"
    elif result.contact_names:
        message = (
            f"你已成功加入「{name}」群聊，此群还有："
            f"{'、'.join(result.contact_names)} 等 {result.contact_total} 人"
        )
    else:
        message = f"你已成功加入「{name}」群聊"
    return InviteCodeJoinResult(
        status=result.status,  # type: ignore[arg-type]
        community_id=result.community.id,
        community_name=name,
        room_id=result.room_id,
        membership=CommunityMembershipPublic(**result.membership.model_dump()),
        contact_names=result.contact_names,
        contact_total=result.contact_total,
        message=message,
    )


@router.get("/communities/{community_id}/brief", response_model=CommunityBriefPublic)
def get_community_brief(
    community_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> CommunityBriefPublic:
    """项目说明. Members only; version 0 means nothing written yet."""
    try:
        return read_brief(session, community_id=community_id, user_id=current_user.id)
    except CommunityError as error:
        fail(error)


@router.put("/communities/{community_id}/brief", response_model=CommunityBriefPublic)
def put_community_brief(
    community_id: uuid.UUID,
    payload: CommunityBriefUpdate,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None),
) -> CommunityBriefPublic:
    """Owner and moderators. If-Match: the version from GET (0 for the first
    save). Replaces every field."""
    version = expected_version(if_match)
    assert version is not None
    try:
        return update_brief(
            session, community_id=community_id, actor_id=current_user.id,
            version=version, data=payload,
        )
    except CommunityError as error:
        fail(error)


@router.post(
    "/communities/{community_id}/brief:draft",
    response_model=CommunityBriefDraft,
    dependencies=AI_GENERATED,
)
def post_community_brief_draft(
    community_id: uuid.UUID,
    payload: CommunityBriefDraftRequest,
    session: SessionDep,
    current_user: CurrentUser,
) -> CommunityBriefDraft:
    """Tiros drafts the brief from ``notes`` and the group's last 150 readable
    messages. Nothing is saved; edit it and PUT it. Owner and moderators;
    counts toward the daily AI quota."""
    try:
        draft_context = read_brief(session, community_id=community_id, user_id=current_user.id)
        if not draft_context.can_edit:
            raise CommunityError("BRIEF_FORBIDDEN", "只有群主和管理员可以编辑项目说明", 403)
        rate_limit("ai_tasks", current_user.id, settings.RATE_LIMIT_AGENT_RUNS_PER_USER)
        check_daily_quota(session, current_user.id, new_run=False)
        return draft_brief(
            session, community_id=community_id, actor_id=current_user.id,
            notes=payload.notes,
        )
    except CommunityError as error:
        fail(error)


@router.post("/communities/{community_id}/brief:apply-summary", response_model=CommunityBriefPublic)
def post_community_brief_apply_summary(
    community_id: uuid.UUID,
    payload: CommunityBriefApplySummary,
    session: SessionDep,
    current_user: CurrentUser,
) -> CommunityBriefPublic:
    """Append a Tiros summary's 已定 and 待办 to ``progress``. Owner and
    moderators; message_id is a TIROS_SUMMARY message of this group."""
    try:
        return apply_summary(
            session, community_id=community_id, actor_id=current_user.id,
            message_id=payload.message_id,
        )
    except CommunityError as error:
        fail(error)
