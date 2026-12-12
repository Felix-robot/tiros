import uuid
from datetime import UTC, datetime
from typing import Any, NoReturn

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlmodel import Session, SQLModel, col, func, or_, select

from app.agent.models import (
    Circle,
    CircleMembership,
    Connection,
    ConnectionMessage,
    ConnectionReadCursor,
    DemandRequest,
    MatchCandidate,
    MatchRun,
    MatchRunEvent,
    Offer,
    OutboxEvent,
    PaShare,
    RequestPatchProposal,
    RequestVersion,
    UserBlock,
    utc_now,
)
from app.api.deps import CurrentUser, SessionDep
from app.api.sse import Batch, Frame, event_stream_response
from app.billing.service import BillingError, check_open_needs
from app.content.follows import remove_follows_between
from app.content.service import name_of, visible_public_profiles
from app.core.config import settings
from app.core.db import engine
from app.core.ratelimit import rate_limit
from app.marketplace.schemas import (
    BlockCreate,
    CandidateChat,
    CandidateReason,
    CircleCreate,
    CircleMemberAdd,
    CirclePublic,
    ConnectionChat,
    ConnectionChatSummary,
    ConnectionCreate,
    ConnectionMessageCreate,
    ConnectionMessagePublic,
    ConnectionPublic,
    ConnectionReadCursorPublic,
    ConnectionReadCursorUpdate,
    MatchCandidatePublic,
    MatchExposureCreate,
    MatchExposureReceipt,
    MatchResultsPublic,
    MatchRunEventPublic,
    MatchRunPublic,
    OfferCreate,
    OfferPublic,
    OfferUpdate,
    ProfilePublic,
    ProfileUpsert,
    RequestCreate,
    RequestFeedback,
    RequestPatchApplyResult,
    RequestPatchProposalPublic,
    RequestPublic,
    RequestUpdate,
)
from app.marketplace.service import (
    DomainError,
    _assert_circle_ids_owned,
    _blocked,
    _sync_visibility_policy,
    assert_user_exists,
    candidate_currently_invitable,
    candidate_currently_visible,
    create_connection,
    create_offer,
    create_request,
    decide_request_patch,
    get_or_create_profile,
    is_offer_visible,
    normalized_tags,
    propose_request_patch,
    record_match_exposures,
    record_request_version,
    run_matching,
    send_connection_message,
    transition_connection,
    validate_offer_activation,
)
from app.models import User

router = APIRouter(tags=["marketplace"])


def fail(error: DomainError) -> NoReturn:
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


def expected_version(if_match: str | None) -> int:
    if if_match is None:
        raise HTTPException(
            status_code=428,
            detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"},
        )
    raw = if_match.strip().removeprefix("W/").strip('"')
    try:
        return int(raw)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_ETAG", "message": "If-Match must be a version"},
        )


def owned_offer(session: SessionDep, offer_id: uuid.UUID, user_id: uuid.UUID) -> Offer:
    offer = session.get(Offer, offer_id)
    if not offer or offer.owner_id != user_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "OFFER_NOT_FOUND", "message": "Offer not found"},
        )
    return offer


def owned_request(
    session: SessionDep, request_id: uuid.UUID, user_id: uuid.UUID
) -> DemandRequest:
    request = session.get(DemandRequest, request_id)
    if not request or request.owner_id != user_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "REQUEST_NOT_FOUND", "message": "Request not found"},
        )
    return request


def assert_version(actual: int, expected: int) -> None:
    if actual != expected:
        raise HTTPException(
            status_code=412,
            detail={
                "code": "VERSION_CONFLICT",
                "message": "Resource changed; reload before editing",
            },
        )


@router.get("/profiles/me", response_model=ProfilePublic)
def get_profile(session: SessionDep, current_user: CurrentUser) -> Any:
    return get_or_create_profile(session, current_user.id)


@router.patch("/profiles/me", response_model=ProfilePublic)
def update_profile(
    data: ProfileUpsert,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> Any:
    profile = get_or_create_profile(session, current_user.id)
    assert_version(profile.version, expected_version(if_match))
    profile.headline = data.headline
    profile.bio = data.bio
    profile.skills = normalized_tags(data.skills)
    profile.location = data.location
    profile.version += 1
    profile.updated_at = utc_now()
    session.add(profile)
    session.commit()
    session.refresh(profile)
    return profile


@router.post("/offers", response_model=OfferPublic, status_code=201)
def post_offer(
    data: OfferCreate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    try:
        offer, created = create_offer(
            session, current_user.id, data, require_idempotency(idempotency_key)
        )
    except DomainError as error:
        fail(error)
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/api/v1/offers/{offer.id}"
    response.headers["ETag"] = f'"{offer.version}"'
    return offer


@router.get("/offers", response_model=list[OfferPublic])
def list_offers(
    session: SessionDep,
    current_user: CurrentUser,
    response: Response,
    offer_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    cursor: uuid.UUID | None = None,
) -> Any:
    query = select(Offer).where(Offer.owner_id == current_user.id)
    if offer_status:
        query = query.where(Offer.status == offer_status)
    if cursor:
        anchor = owned_offer(session, cursor, current_user.id)
        query = query.where(
            (Offer.created_at < anchor.created_at)
            | ((Offer.created_at == anchor.created_at) & (Offer.id > anchor.id))
        )
    rows = session.exec(
        query.order_by(col(Offer.created_at).desc(), col(Offer.id)).limit(limit + 1)
    ).all()
    page = rows[:limit]
    if len(rows) > limit and page:
        response.headers["X-Next-Cursor"] = str(page[-1].id)
    return page


@router.get("/offers/{offer_id}", response_model=OfferPublic)
def get_offer(
    offer_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    offer = owned_offer(session, offer_id, current_user.id)
    response.headers["ETag"] = f'"{offer.version}"'
    return offer


@router.patch("/offers/{offer_id}", response_model=OfferPublic)
def patch_offer(
    offer_id: uuid.UUID,
    data: OfferUpdate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> Any:
    offer = owned_offer(session, offer_id, current_user.id)
    assert_version(offer.version, expected_version(if_match))
    updates = data.model_dump(exclude_unset=True)
    if "tags" in updates:
        updates["tags"] = normalized_tags(updates["tags"])
    if "circle_ids" in updates:
        updates["circle_ids"] = [str(item) for item in updates["circle_ids"]]
        try:
            _assert_circle_ids_owned(session, current_user.id, updates["circle_ids"])
        except DomainError as error:
            fail(error)
    offer.sqlmodel_update(updates)
    offer.version += 1
    offer.updated_at = utc_now()
    session.add(offer)
    _sync_visibility_policy(
        session,
        owner_id=current_user.id,
        resource_type="offer",
        resource_id=offer.id,
        scope=offer.visibility_scope,
        circle_ids=offer.circle_ids,
    )
    session.add(
        OutboxEvent(
            aggregate_type="offer",
            aggregate_id=offer.id,
            event_type="OFFER_CHANGED",
            payload={"offer_id": str(offer.id), "version": offer.version},
        )
    )
    session.commit()
    session.refresh(offer)
    response.headers["ETag"] = f'"{offer.version}"'
    return offer


def change_offer_status(
    offer: Offer, target: str, session: SessionDep, response: Response
) -> Offer:
    allowed = {
        "ACTIVE": {"DRAFT", "PAUSED"},
        "PAUSED": {"ACTIVE"},
    }
    if offer.status == target:
        return offer
    if offer.status not in allowed[target]:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "INVALID_OFFER_STATE",
                "message": "Invalid state transition",
            },
        )
    if target == "ACTIVE" and (
        offer.capacity <= 0
        or (offer.expires_at and offer.expires_at <= datetime.now(UTC))
    ):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "OFFER_UNAVAILABLE",
                "message": "Offer cannot be activated",
            },
        )
    if target == "ACTIVE":
        try:
            validate_offer_activation(session, offer, offer.owner_id)
        except DomainError as error:
            fail(error)
    offer.status = target
    offer.version += 1
    offer.updated_at = utc_now()
    session.add(offer)
    session.add(
        OutboxEvent(
            aggregate_type="offer",
            aggregate_id=offer.id,
            event_type=f"OFFER_{target}",
            payload={"offer_id": str(offer.id), "version": offer.version},
        )
    )
    session.commit()
    session.refresh(offer)
    response.headers["ETag"] = f'"{offer.version}"'
    return offer


@router.post("/offers/{offer_id}:activate", response_model=OfferPublic)
def activate_offer(
    offer_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return change_offer_status(
        owned_offer(session, offer_id, current_user.id), "ACTIVE", session, response
    )


@router.post("/offers/{offer_id}:pause", response_model=OfferPublic)
def pause_offer(
    offer_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return change_offer_status(
        owned_offer(session, offer_id, current_user.id), "PAUSED", session, response
    )


@router.post("/circles", response_model=CirclePublic, status_code=201)
def create_circle(
    data: CircleCreate, session: SessionDep, current_user: CurrentUser
) -> Any:
    circle = Circle(
        name=data.name, description=data.description, owner_id=current_user.id
    )
    session.add(circle)
    session.flush()
    session.add(
        CircleMembership(circle_id=circle.id, user_id=current_user.id, role="OWNER")
    )
    session.commit()
    session.refresh(circle)
    return {**circle.model_dump(), "member_count": 1}


@router.get("/circles", response_model=list[CirclePublic])
def list_circles(session: SessionDep, current_user: CurrentUser) -> Any:
    circles = session.exec(
        select(Circle)
        .where(Circle.owner_id == current_user.id)
        .order_by(col(Circle.id))
    ).all()
    result = []
    for circle in circles:
        count = session.exec(
            select(func.count())
            .select_from(CircleMembership)
            .where(
                CircleMembership.circle_id == circle.id,
                CircleMembership.status == "ACTIVE",
            )
        ).one()
        result.append({**circle.model_dump(), "member_count": count})
    return result


@router.get("/circles/{circle_id}", response_model=CirclePublic)
def get_circle(
    circle_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    circle = session.get(Circle, circle_id)
    if not circle or circle.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Circle not found")
    count = session.exec(
        select(func.count())
        .select_from(CircleMembership)
        .where(
            CircleMembership.circle_id == circle.id,
            CircleMembership.status == "ACTIVE",
        )
    ).one()
    return {**circle.model_dump(), "member_count": count}


@router.post("/circles/{circle_id}/members", status_code=204)
def add_circle_member(
    circle_id: uuid.UUID,
    data: CircleMemberAdd,
    session: SessionDep,
    current_user: CurrentUser,
) -> Response:
    circle = session.get(Circle, circle_id)
    if not circle or circle.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Circle not found")
    try:
        assert_user_exists(session, data.user_id)
    except DomainError as error:
        fail(error)
    membership = session.exec(
        select(CircleMembership).where(
            CircleMembership.circle_id == circle.id,
            CircleMembership.user_id == data.user_id,
        )
    ).first()
    if membership:
        membership.status = "ACTIVE"
    else:
        membership = CircleMembership(circle_id=circle.id, user_id=data.user_id)
    session.add(membership)
    session.commit()
    return Response(status_code=204)


@router.post("/blocks", status_code=204)
def block_user(
    data: BlockCreate, session: SessionDep, current_user: CurrentUser
) -> Response:
    if data.user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot block self")
    try:
        assert_user_exists(session, data.user_id)
    except DomainError as error:
        fail(error)
    existing = session.exec(
        select(UserBlock).where(
            UserBlock.blocker_id == current_user.id,
            UserBlock.blocked_id == data.user_id,
        )
    ).first()
    if not existing:
        session.add(UserBlock(blocker_id=current_user.id, blocked_id=data.user_id))
    # A block also ends any follow in either direction.
    remove_follows_between(session, current_user.id, data.user_id)
    session.commit()
    return Response(status_code=204)


class BlockedUserPublic(SQLModel):
    user_id: uuid.UUID
    handle: str | None = None
    display_name: str | None = None
    blocked_at: datetime


@router.get("/blocks", response_model=list[BlockedUserPublic])
def list_blocks(session: SessionDep, current_user: CurrentUser) -> list[BlockedUserPublic]:
    """屏蔽名单（V9 设置 › 隐私 › 屏蔽名单），只有本人能看。"""

    from app.content.profiles import PublicProfile

    rows = session.exec(
        select(UserBlock, PublicProfile)
        .join(PublicProfile, col(PublicProfile.user_id) == col(UserBlock.blocked_id), isouter=True)
        .where(UserBlock.blocker_id == current_user.id)
        .order_by(col(UserBlock.created_at).desc())
    ).all()
    return [
        BlockedUserPublic(
            user_id=block.blocked_id,
            handle=profile.handle if profile else None,
            display_name=profile.display_name if profile else None,
            blocked_at=block.created_at,
        )
        for block, profile in rows
    ]


@router.delete("/blocks/{user_id}", status_code=204)
def unblock_user(user_id: uuid.UUID, session: SessionDep, current_user: CurrentUser) -> Response:
    """解除屏蔽（幂等）。之前的关注关系不会自动恢复。"""

    block = session.exec(
        select(UserBlock).where(
            UserBlock.blocker_id == current_user.id, UserBlock.blocked_id == user_id
        )
    ).first()
    if block is not None:
        session.delete(block)
        session.commit()
    return Response(status_code=204)


@router.post("/requests", response_model=RequestPublic, status_code=201)
def post_request(
    data: RequestCreate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    try:
        request, created = create_request(
            session, current_user.id, data, require_idempotency(idempotency_key)
        )
    except DomainError as error:
        fail(error)
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/api/v1/requests/{request.id}"
    response.headers["ETag"] = f'"{request.version}"'
    return request


@router.get("/requests", response_model=list[RequestPublic])
def list_requests(
    session: SessionDep,
    current_user: CurrentUser,
    response: Response,
    request_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    cursor: uuid.UUID | None = None,
) -> Any:
    query = select(DemandRequest).where(DemandRequest.owner_id == current_user.id)
    if request_status:
        query = query.where(DemandRequest.status == request_status)
    if cursor:
        anchor = owned_request(session, cursor, current_user.id)
        query = query.where(
            (DemandRequest.created_at < anchor.created_at)
            | (
                (DemandRequest.created_at == anchor.created_at)
                & (DemandRequest.id > anchor.id)
            )
        )
    rows = session.exec(
        query.order_by(
            col(DemandRequest.created_at).desc(), col(DemandRequest.id)
        ).limit(limit + 1)
    ).all()
    page = rows[:limit]
    if len(rows) > limit and page:
        response.headers["X-Next-Cursor"] = str(page[-1].id)
    return page


@router.get("/requests/{request_id}", response_model=RequestPublic)
def get_request(
    request_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    request = owned_request(session, request_id, current_user.id)
    response.headers["ETag"] = f'"{request.version}"'
    return request


@router.patch("/requests/{request_id}", response_model=RequestPublic)
def patch_request(
    request_id: uuid.UUID,
    data: RequestUpdate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    if_match: str | None = Header(default=None, alias="If-Match"),
) -> Any:
    request = owned_request(session, request_id, current_user.id)
    assert_version(request.version, expected_version(if_match))
    if request.status in {"FULFILLED", "CANCELLED", "EXPIRED"}:
        raise HTTPException(status_code=409, detail="Terminal request cannot be edited")
    updates = data.model_dump(exclude_unset=True)
    for key in ("required_tags", "optional_tags"):
        if key in updates:
            updates[key] = normalized_tags(updates[key])
    if "circle_ids" in updates:
        updates["circle_ids"] = [str(item) for item in updates["circle_ids"]]
        try:
            _assert_circle_ids_owned(session, current_user.id, updates["circle_ids"])
        except DomainError as error:
            fail(error)
    request.sqlmodel_update(updates)
    request.version += 1
    request.updated_at = utc_now()
    session.add(request)
    record_request_version(session, request, "UPDATED")
    _sync_visibility_policy(
        session,
        owner_id=current_user.id,
        resource_type="request",
        resource_id=request.id,
        scope=request.visibility_scope,
        circle_ids=request.circle_ids,
    )
    session.add(
        OutboxEvent(
            aggregate_type="demand_request",
            aggregate_id=request.id,
            event_type="REQUEST_CHANGED",
            payload={"request_id": str(request.id), "version": request.version},
        )
    )
    session.commit()
    session.refresh(request)
    response.headers["ETag"] = f'"{request.version}"'
    return request


def change_request_status(
    request: DemandRequest, target: str, session: SessionDep, response: Response
) -> DemandRequest:
    allowed = {
        "OPEN": {"DRAFT", "PAUSED"},
        "PAUSED": {"OPEN"},
        "FULFILLED": {"OPEN"},
        "CANCELLED": {"DRAFT", "OPEN", "PAUSED"},
    }
    if request.status == target:
        return request
    if request.status not in allowed[target]:
        raise HTTPException(status_code=409, detail="Invalid request state transition")
    if (
        target == "OPEN"
        and request.expires_at
        and request.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(
            status_code=409, detail="Expired request cannot be activated"
        )
    if target == "OPEN" and request.execution_scope != "PRIVATE_SEARCH":
        try:
            check_open_needs(session, request.owner_id)
        except BillingError as error:
            raise HTTPException(
                status_code=error.status_code,
                detail={"code": error.code, "message": error.message},
            )
    request.status = target
    request.version += 1
    request.updated_at = utc_now()
    if target == "OPEN":
        request.confirmed_at = utc_now()
    session.add(request)
    record_request_version(session, request, f"STATUS_{target}")
    session.add(
        OutboxEvent(
            aggregate_type="demand_request",
            aggregate_id=request.id,
            event_type=f"REQUEST_{target}",
            payload={"request_id": str(request.id), "version": request.version},
        )
    )
    session.commit()
    session.refresh(request)
    response.headers["ETag"] = f'"{request.version}"'
    return request


@router.post("/requests/{request_id}:activate", response_model=RequestPublic)
def activate_request(
    request_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return change_request_status(
        owned_request(session, request_id, current_user.id), "OPEN", session, response
    )


@router.post("/requests/{request_id}:pause", response_model=RequestPublic)
def pause_request(
    request_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return change_request_status(
        owned_request(session, request_id, current_user.id), "PAUSED", session, response
    )


@router.post("/requests/{request_id}:complete", response_model=RequestPublic)
def complete_request(
    request_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return change_request_status(
        owned_request(session, request_id, current_user.id),
        "FULFILLED",
        session,
        response,
    )


@router.delete("/requests/{request_id}", status_code=204)
def cancel_request(
    request_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Response:
    change_request_status(
        owned_request(session, request_id, current_user.id),
        "CANCELLED",
        session,
        Response(),
    )
    return Response(status_code=204)


@router.get("/requests/{request_id}/versions", response_model=list[dict[str, Any]])
def list_request_versions(
    request_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    owned_request(session, request_id, current_user.id)
    return session.exec(
        select(RequestVersion)
        .where(RequestVersion.request_id == request_id)
        .order_by(col(RequestVersion.version))
    ).all()


@router.post(
    "/requests/{request_id}/feedback",
    response_model=RequestPatchProposalPublic,
    status_code=201,
)
def post_request_feedback(
    request_id: uuid.UUID,
    data: RequestFeedback,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    request = owned_request(session, request_id, current_user.id)
    try:
        return propose_request_patch(
            session,
            request=request,
            owner_id=current_user.id,
            feedback=data.feedback,
        )
    except DomainError as error:
        fail(error)


def _decide_request_patch_endpoint(
    proposal_id: uuid.UUID,
    *,
    approved: bool,
    session: SessionDep,
    user_id: uuid.UUID,
) -> RequestPatchApplyResult:
    proposal = session.get(RequestPatchProposal, proposal_id)
    if not proposal or proposal.owner_id != user_id:
        raise HTTPException(status_code=404, detail="Request patch not found")
    try:
        request, match_run = decide_request_patch(
            session,
            proposal=proposal,
            owner_id=user_id,
            approved=approved,
        )
    except DomainError as error:
        fail(error)
    session.refresh(proposal)
    return RequestPatchApplyResult(
        proposal=RequestPatchProposalPublic.model_validate(
            proposal, from_attributes=True
        ),
        request=(
            RequestPublic.model_validate(request, from_attributes=True)
            if request
            else None
        ),
        match_run=(
            MatchRunPublic.model_validate(match_run, from_attributes=True)
            if match_run
            else None
        ),
    )


@router.post(
    "/request-patches/{proposal_id}:approve",
    response_model=RequestPatchApplyResult,
)
def approve_request_patch(
    proposal_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return _decide_request_patch_endpoint(
        proposal_id, approved=True, session=session, user_id=current_user.id
    )


@router.post(
    "/request-patches/{proposal_id}:reject",
    response_model=RequestPatchApplyResult,
)
def reject_request_patch(
    proposal_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    return _decide_request_patch_endpoint(
        proposal_id, approved=False, session=session, user_id=current_user.id
    )


@router.post(
    "/requests/{request_id}/match-runs",
    response_model=MatchRunPublic,
    status_code=status.HTTP_202_ACCEPTED,
)
def post_match_run(
    request_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    rate_limit("match_runs", current_user.id, settings.RATE_LIMIT_MATCH_RUNS_PER_USER)
    try:
        run, created = run_matching(
            session,
            request_id=request_id,
            owner_id=current_user.id,
            idempotency_key=require_idempotency(idempotency_key),
        )
    except DomainError as error:
        fail(error)
    response.status_code = 202 if created else 200
    response.headers["Location"] = f"/api/v1/match-runs/{run.id}"
    return run


@router.get("/match-runs/{run_id}", response_model=MatchRunPublic)
def get_match_run(
    run_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    run = session.get(MatchRun, run_id)
    if not run or run.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Match run not found")
    return run


@router.get("/match-runs/{run_id}/event-log", response_model=list[MatchRunEventPublic])
def list_match_run_events(
    run_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    after: int = Query(default=0, ge=0),
) -> Any:
    run = session.get(MatchRun, run_id)
    if not run or run.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Match run not found")
    return session.exec(
        select(MatchRunEvent)
        .where(MatchRunEvent.match_run_id == run.id, MatchRunEvent.seq > after)
        .order_by(col(MatchRunEvent.seq))
    ).all()


@router.get("/match-runs/{run_id}/events")
def stream_match_run_events(
    run_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    last_event_id: int | None = Header(default=None, alias="Last-Event-ID"),
) -> StreamingResponse:
    run = session.get(MatchRun, run_id)
    if not run or run.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Match run not found")
    user_id = current_user.id
    # Give the request's pooled connection back before streaming starts.
    session.close()

    def poll(cursor: int) -> Batch:
        with Session(engine) as event_session:
            # Status first: events written before it changed are then visible.
            current = event_session.get(MatchRun, run_id)
            events = event_session.exec(
                select(MatchRunEvent)
                .where(
                    MatchRunEvent.match_run_id == run_id,
                    MatchRunEvent.seq > cursor,
                )
                .order_by(col(MatchRunEvent.seq))
            ).all()
            frames = [
                Frame(id=event.seq, event=event.event_type, data=event.payload)
                for event in events
            ]
            done = current is None or current.status in {"COMPLETED", "FAILED"}
        return Batch(frames=frames, done=done)

    return event_stream_response(
        user_id=user_id, poll=poll, cursor=last_event_id or 0, max_idle_cycles=240
    )


def candidate_public(
    session: Session, viewer_id: uuid.UUID, candidate: MatchCandidate, *, can_invite: bool
) -> MatchCandidatePublic:
    evidence = candidate.evidence_snapshot
    owner = visible_public_profiles(
        session, viewer_id, [candidate.candidate_owner_id], recommend=True
    ).get(candidate.candidate_owner_id)
    return MatchCandidatePublic(
        candidate_id=candidate.id,
        offer_id=candidate.offer_id,
        rank=candidate.rank,
        title=str(evidence["title"]),
        description=evidence.get("description"),
        tags=list(evidence.get("tags", [])),
        location=evidence.get("location"),
        reasons=[
            CandidateReason.model_validate(reason) for reason in candidate.reasons
        ],
        can_invite=can_invite,
        user_id=owner.user_id if owner else None,
        display_name=owner.display_name if owner else None,
        handle=owner.handle if owner else None,
        avatar_media_id=owner.avatar_media_id if owner else None,
        headline=(owner.headline or None) if owner else None,
        institution=(owner.institution or None) if owner else None,
    )


@router.get("/match-runs/{run_id}/results", response_model=MatchResultsPublic)
def list_match_results(
    run_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    limit: int = 20,
    cursor: uuid.UUID | None = None,
) -> Any:
    run = session.get(MatchRun, run_id)
    if not run or run.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Match run not found")
    query = select(MatchCandidate).where(MatchCandidate.match_run_id == run.id)
    if cursor:
        anchor = session.get(MatchCandidate, cursor)
        if not anchor or anchor.match_run_id != run.id:
            raise HTTPException(status_code=400, detail="Invalid cursor")
        query = query.where(MatchCandidate.rank > anchor.rank)
    rows = session.exec(query.order_by(col(MatchCandidate.rank))).all()
    eligible = [item for item in rows if candidate_currently_visible(session, item, current_user.id)]
    page_limit = min(limit, 100)
    has_more = len(eligible) > page_limit
    page = eligible[:page_limit]
    return MatchResultsPublic(
        match_run_id=run.id,
        algorithm_version=run.algorithm_version,
        items=[candidate_public(session, current_user.id, item, can_invite=candidate_currently_invitable(
            session, item, current_user.id
        )) for item in page],
        next_cursor=str(page[-1].id) if has_more and page else None,
        has_more=has_more,
    )


@router.post("/match-runs/{run_id}/exposures", response_model=MatchExposureReceipt)
def post_match_exposures(
    run_id: uuid.UUID,
    payload: MatchExposureCreate,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    try:
        recorded = record_match_exposures(
            session,
            run_id=run_id,
            owner_id=current_user.id,
            items=[(item.candidate_id, item.position) for item in payload.items],
            idempotency_key=require_idempotency(idempotency_key),
        )
    except DomainError as error:
        fail(error)
    return MatchExposureReceipt(recorded=recorded)


@router.get(
    "/match-runs/{run_id}/results/{candidate_id}",
    response_model=MatchCandidatePublic,
)
def get_match_candidate(
    run_id: uuid.UUID,
    candidate_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    run = session.get(MatchRun, run_id)
    candidate = session.get(MatchCandidate, candidate_id)
    if (
        not run
        or run.owner_id != current_user.id
        or not candidate
        or candidate.match_run_id != run.id
        or not candidate_currently_visible(session, candidate, current_user.id)
    ):
        raise HTTPException(status_code=404, detail="Match candidate not found")
    return candidate_public(session, current_user.id, candidate, can_invite=candidate_currently_invitable(
        session, candidate, current_user.id
    ))


def owned_chat_connection(
    session: SessionDep, connection_id: uuid.UUID, owner_id: uuid.UUID, *, lock: bool = False,
) -> Connection:
    query = select(Connection).where(
        Connection.id == connection_id,
        or_(Connection.requester_id == owner_id, Connection.recipient_id == owner_id),
    )
    connection = session.exec(query.with_for_update() if lock else query).first()
    if not connection:
        raise HTTPException(status_code=404, detail="Connection not found")
    return connection


def chat_title(
    session: Session, connection: Connection, candidate: MatchCandidate | None, owner_id: uuid.UUID
) -> str:
    """The requester sees the offer they invited; the recipient sees the
    request they were invited to."""
    if connection.requester_id == owner_id and candidate:
        return str(candidate.evidence_snapshot["title"])
    return request_title(session, connection) or "需求方"


def request_title(session: Session, connection: Connection) -> str | None:
    request = session.get(DemandRequest, connection.request_id)
    return request.goal if request else None


def connection_peer(session: Session, connection: Connection, viewer_id: uuid.UUID) -> dict[str, Any]:
    peer_id = connection.recipient_id if connection.requester_id == viewer_id else connection.requester_id
    profile = visible_public_profiles(session, viewer_id, [peer_id]).get(peer_id)
    user = session.get(User, peer_id)
    return {
        "peer_user_id": peer_id,
        "peer_display_name": name_of(peer_id, profile, user),
        "peer_handle": profile.handle if profile else None,
        "peer_avatar_media_id": profile.avatar_media_id if profile else None,
    }


def connection_read_cursor(
    session: Session, connection_id: uuid.UUID, user_id: uuid.UUID
) -> ConnectionReadCursor | None:
    return session.exec(select(ConnectionReadCursor).where(
        ConnectionReadCursor.connection_id == connection_id,
        ConnectionReadCursor.user_id == user_id,
    )).first()


def connection_unread(session: Session, connection: Connection, user_id: uuid.UUID) -> int:
    """Messages from the other side after my read cursor; the invitation
    itself counts for the recipient until read."""
    cursor = connection_read_cursor(session, connection.id, user_id)
    since = cursor.last_read_at if cursor else None
    query = select(func.count()).select_from(ConnectionMessage).where(
        ConnectionMessage.connection_id == connection.id,
        ConnectionMessage.sender_id != user_id,
    )
    if since is not None:
        query = query.where(col(ConnectionMessage.created_at) > since)
    count = int(session.exec(query).one())
    if connection.recipient_id == user_id and since is None:
        count += 1
    return count


def connection_public(session: Session, connection: Connection) -> ConnectionPublic:
    return ConnectionPublic.model_validate(
        {**connection.model_dump(), "request_title": request_title(session, connection)}
    )


@router.get("/match-candidates/{candidate_id}/chat", response_model=CandidateChat)
def get_candidate_chat(candidate_id: uuid.UUID, session: SessionDep, current_user: CurrentUser) -> CandidateChat:
    candidate = session.get(MatchCandidate, candidate_id)
    run = session.get(MatchRun, candidate.match_run_id) if candidate else None
    if not candidate or not run or run.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail="Match candidate not found")
    connection = session.exec(select(Connection).where(
        Connection.requester_id == current_user.id,
        Connection.request_id == run.request_id,
        Connection.offer_id == candidate.offer_id,
    )).first()
    if connection is None and not candidate_currently_visible(session, candidate, current_user.id):
        raise HTTPException(status_code=404, detail="Match candidate not found")
    offer = session.get(Offer, candidate.offer_id)
    share_id = None
    if (
        offer
        and offer.owner_id == candidate.candidate_owner_id
        and is_offer_visible(session, offer, current_user.id)
        and not _blocked(session, current_user.id, offer.owner_id)
    ):
        share_id = session.exec(
            select(PaShare.id).where(PaShare.owner_id == offer.owner_id)
        ).first()
    return CandidateChat(
        title=str(candidate.evidence_snapshot["title"]),
        request_id=run.request_id,
        match_run_id=run.id,
        connection_id=connection.id if connection else None,
        pa_share_id=share_id,
        can_invite=candidate_currently_invitable(session, candidate, current_user.id),
    )


@router.get("/connection-chats", response_model=list[ConnectionChatSummary])
def list_connection_chats(session: SessionDep, current_user: CurrentUser) -> list[ConnectionChatSummary]:
    last_body = (
        select(ConnectionMessage.body)
        .where(ConnectionMessage.connection_id == Connection.id)
        .order_by(col(ConnectionMessage.created_at).desc(), col(ConnectionMessage.id).desc())
        .limit(1)
        .scalar_subquery()
    )
    rows = session.exec(
        select(Connection, MatchCandidate, last_body)
        .join(MatchCandidate, col(MatchCandidate.id) == Connection.candidate_id)
        .where(or_(Connection.requester_id == current_user.id, Connection.recipient_id == current_user.id))
        .order_by(col(Connection.updated_at).desc(), col(Connection.id))
        .limit(100)
    ).all()
    return [
        ConnectionChatSummary(
            id=connection.id,
            title=chat_title(session, connection, candidate, current_user.id),
            latest_message=latest or connection.initial_message,
            updated_at=connection.updated_at,
            unread_count=connection_unread(session, connection, current_user.id),
            **connection_peer(session, connection, current_user.id),
        )
        for connection, candidate, latest in rows
    ]


@router.get("/connections/{connection_id}/messages", response_model=ConnectionChat)
def list_connection_messages(
    connection_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    before: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=100),
) -> ConnectionChat:
    connection = owned_chat_connection(session, connection_id, current_user.id)
    query = select(ConnectionMessage).where(ConnectionMessage.connection_id == connection.id)
    if before:
        anchor = session.get(ConnectionMessage, before)
        if not anchor or anchor.connection_id != connection.id:
            raise HTTPException(status_code=404, detail="Message not found")
        query = query.where(
            (ConnectionMessage.created_at < anchor.created_at)
            | ((ConnectionMessage.created_at == anchor.created_at) & (ConnectionMessage.id < anchor.id))
        )
    rows = session.exec(
        query.order_by(col(ConnectionMessage.created_at).desc(), col(ConnectionMessage.id).desc())
        .limit(limit + 1)
    ).all()
    older_than = rows[limit - 1].id if len(rows) > limit else None
    messages = [
        ConnectionMessagePublic(id=row.id, body=row.body, sender_id=row.sender_id, created_at=row.created_at)
        for row in reversed(rows[:limit])
    ]
    if older_than is None:
        messages.insert(0, ConnectionMessagePublic(
            id=connection.id,
            sender_id=connection.requester_id,
            body=connection.initial_message,
            created_at=connection.created_at,
        ))
    return ConnectionChat(
        id=connection.id,
        title=chat_title(session, connection, session.get(MatchCandidate, connection.candidate_id), current_user.id),
        status=connection.status,
        requester_id=connection.requester_id,
        candidate_id=connection.candidate_id,
        messages=messages,
        older_than=older_than,
        unread_count=connection_unread(session, connection, current_user.id),
        **connection_peer(session, connection, current_user.id),
    )


def read_cursor_public(session: Session, connection: Connection, user_id: uuid.UUID) -> ConnectionReadCursorPublic:
    cursor = connection_read_cursor(session, connection.id, user_id)
    return ConnectionReadCursorPublic(
        connection_id=connection.id, user_id=user_id,
        last_read_message_id=cursor.last_read_message_id if cursor else None,
        last_read_at=cursor.last_read_at if cursor else None,
        unread_count=connection_unread(session, connection, user_id),
    )


@router.get("/connections/{connection_id}/read-cursor", response_model=ConnectionReadCursorPublic)
def get_connection_read_cursor(
    connection_id: uuid.UUID, session: SessionDep, current_user: CurrentUser,
) -> ConnectionReadCursorPublic:
    connection = owned_chat_connection(session, connection_id, current_user.id)
    return read_cursor_public(session, connection, current_user.id)


@router.post("/connections/{connection_id}/read-cursor", response_model=ConnectionReadCursorPublic)
def post_connection_read_cursor(
    connection_id: uuid.UUID, data: ConnectionReadCursorUpdate,
    session: SessionDep, current_user: CurrentUser,
) -> ConnectionReadCursorPublic:
    """Mark the chat read up to a message. Never moves backwards."""
    connection = owned_chat_connection(session, connection_id, current_user.id)
    if data.last_read_message_id == connection.id:
        read_at = connection.created_at
    else:
        message = session.get(ConnectionMessage, data.last_read_message_id)
        if message is None or message.connection_id != connection.id:
            raise HTTPException(status_code=404, detail={"code": "MESSAGE_NOT_FOUND", "message": "Message not found"})
        read_at = message.created_at
    cursor = connection_read_cursor(session, connection.id, current_user.id)
    if cursor is None:
        cursor = ConnectionReadCursor(connection_id=connection.id, user_id=current_user.id)
    if cursor.last_read_at is None or _aware(read_at) > _aware(cursor.last_read_at):
        cursor.last_read_at = read_at
        cursor.last_read_message_id = data.last_read_message_id
    cursor.updated_at = datetime.now(UTC)
    session.add(cursor)
    session.commit()
    return read_cursor_public(session, connection, current_user.id)


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


@router.post("/connections/{connection_id}/messages", response_model=ConnectionMessagePublic, status_code=201)
def post_connection_message(
    connection_id: uuid.UUID, data: ConnectionMessageCreate, session: SessionDep, current_user: CurrentUser,
) -> ConnectionMessage:
    rate_limit("messages", current_user.id, settings.RATE_LIMIT_MESSAGES_PER_USER)
    connection = owned_chat_connection(session, connection_id, current_user.id, lock=True)
    try:
        return send_connection_message(
            session,
            connection=connection,
            sender_id=current_user.id,
            client_message_id=data.client_message_id,
            body=data.body,
        )
    except DomainError as error:
        fail(error)


@router.post("/connections", response_model=ConnectionPublic, status_code=201)
def post_connection(
    data: ConnectionCreate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    try:
        connection, created = create_connection(
            session,
            requester_id=current_user.id,
            request_id=data.request_id,
            match_run_id=data.match_run_id,
            candidate_id=data.candidate_id,
            initial_message=data.initial_message,
            idempotency_key=require_idempotency(idempotency_key),
        )
    except DomainError as error:
        fail(error)
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/api/v1/connections/{connection.id}"
    return connection_public(session, connection)


@router.get("/connections", response_model=list[ConnectionPublic])
def list_connections(
    session: SessionDep,
    current_user: CurrentUser,
    response: Response,
    role: str = "any",
    connection_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    cursor: uuid.UUID | None = None,
) -> Any:
    query = select(Connection)
    if role == "requester":
        query = query.where(Connection.requester_id == current_user.id)
    elif role == "recipient":
        query = query.where(Connection.recipient_id == current_user.id)
    else:
        query = query.where(
            or_(
                Connection.requester_id == current_user.id,
                Connection.recipient_id == current_user.id,
            )
        )
    if connection_status:
        query = query.where(Connection.status == connection_status)
    if cursor:
        anchor = session.get(Connection, cursor)
        if not anchor or current_user.id not in {
            anchor.requester_id,
            anchor.recipient_id,
        }:
            raise HTTPException(status_code=400, detail="Invalid cursor")
        query = query.where(
            (Connection.created_at < anchor.created_at)
            | (
                (Connection.created_at == anchor.created_at)
                & (Connection.id > anchor.id)
            )
        )
    rows = session.exec(
        query.order_by(col(Connection.created_at).desc(), col(Connection.id)).limit(
            limit + 1
        )
    ).all()
    page = rows[:limit]
    if len(rows) > limit and page:
        response.headers["X-Next-Cursor"] = str(page[-1].id)
    return [connection_public(session, item) for item in page]


@router.get("/connections/{connection_id}", response_model=ConnectionPublic)
def get_connection(
    connection_id: uuid.UUID, session: SessionDep, current_user: CurrentUser
) -> Any:
    connection = session.get(Connection, connection_id)
    if not connection or current_user.id not in {
        connection.requester_id,
        connection.recipient_id,
    }:
        raise HTTPException(status_code=404, detail="Connection not found")
    return connection_public(session, connection)


def connection_transition(
    connection_id: uuid.UUID,
    target: str,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None,
) -> Connection:
    connection = session.get(Connection, connection_id)
    if not connection:
        raise HTTPException(status_code=404, detail="Connection not found")
    try:
        return transition_connection(
            session,
            connection=connection,
            actor_id=current_user.id,
            target=target,
            idempotency_key=require_idempotency(idempotency_key),
        )
    except DomainError as error:
        fail(error)


@router.post("/connections/{connection_id}:accept", response_model=ConnectionPublic)
def accept_connection(
    connection_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    return connection_public(session, connection_transition(
        connection_id, "ACCEPTED", session, current_user, idempotency_key
    ))


@router.post("/connections/{connection_id}:decline", response_model=ConnectionPublic)
def decline_connection(
    connection_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> Any:
    return connection_public(session, connection_transition(
        connection_id, "DECLINED", session, current_user, idempotency_key
    ))
