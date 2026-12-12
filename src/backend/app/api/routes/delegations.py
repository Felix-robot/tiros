import uuid
from typing import NoReturn

from fastapi import APIRouter, Header, HTTPException, Response, status

from app.agent.delegation import (
    DelegationCreate,
    DelegationError,
    DelegationPublic,
    DelegationResult,
    DelegationRoundPublic,
    create_delegation,
    get_delegation,
    list_delegation_rounds,
    submit_delegation_result,
)
from app.api.deps import CurrentUser, SessionDep
from app.core.config import settings

router = APIRouter(tags=["agent-delegations"])


def require_delegation_enabled() -> None:
    if not settings.AGENT_DELEGATION_ENABLED:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "AGENT_DELEGATION_NOT_ENABLED",
                "message": (
                    "Agent delegation requires pilot validation and privacy review"
                ),
            },
        )


def fail(error: DelegationError) -> NoReturn:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    )


def require_idempotency(value: str | None) -> str:
    if not value:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "IDEMPOTENCY_KEY_REQUIRED",
                "message": "Idempotency-Key is required",
            },
        )
    return value


@router.post(
    "/match-runs/{match_run_id}/results/{candidate_id}/delegations",
    response_model=DelegationPublic,
    status_code=status.HTTP_201_CREATED,
)
def post_delegation(
    match_run_id: uuid.UUID,
    candidate_id: uuid.UUID,
    payload: DelegationCreate,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> DelegationPublic:
    require_delegation_enabled()
    try:
        delegation, created = create_delegation(
            session,
            requester_id=current_user.id,
            match_run_id=match_run_id,
            candidate_id=candidate_id,
            idempotency_key=require_idempotency(idempotency_key),
            data=payload,
        )
    except DelegationError as error:
        fail(error)
    response.status_code = 201 if created else 200
    response.headers["ETag"] = f'"{delegation.version}"'
    return DelegationPublic(**delegation.model_dump())


@router.get("/delegations/{delegation_id}", response_model=DelegationPublic)
def get_delegation_endpoint(
    delegation_id: uuid.UUID,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> DelegationPublic:
    try:
        delegation = get_delegation(
            session, delegation_id=delegation_id, actor_id=current_user.id
        )
    except DelegationError as error:
        fail(error)
    response.headers["ETag"] = f'"{delegation.version}"'
    return DelegationPublic(**delegation.model_dump())


@router.post("/delegations/{delegation_id}/results", response_model=DelegationPublic)
def post_delegation_result(
    delegation_id: uuid.UUID,
    payload: DelegationResult,
    response: Response,
    session: SessionDep,
    current_user: CurrentUser,
) -> DelegationPublic:
    require_delegation_enabled()
    try:
        delegation = submit_delegation_result(
            session,
            delegation_id=delegation_id,
            actor_id=current_user.id,
            data=payload,
        )
    except DelegationError as error:
        fail(error)
    response.headers["ETag"] = f'"{delegation.version}"'
    return DelegationPublic(**delegation.model_dump())


@router.get(
    "/delegations/{delegation_id}/rounds",
    response_model=list[DelegationRoundPublic],
)
def get_delegation_rounds(
    delegation_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> list[DelegationRoundPublic]:
    try:
        rounds = list_delegation_rounds(
            session, delegation_id=delegation_id, actor_id=current_user.id
        )
    except DelegationError as error:
        fail(error)
    return [DelegationRoundPublic(**item.model_dump()) for item in rounds]
