import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal, NoReturn

from pydantic import BaseModel, Field, model_validator
from sqlmodel import Session, col, select

from app.agent.models import (
    AgentDelegation,
    AgentDelegationRound,
    DemandRequest,
    MatchCandidate,
    MatchRun,
    Offer,
    OutboxEvent,
    utc_now,
)
from app.community.models import CommunityProfileProjection
from app.community.policy import active_membership_for

DISCLOSABLE_FIELDS = {
    "headline",
    "skills",
    "interests",
    "availability",
    "location_scope",
    "approved_summary",
}
PROHIBITED_CONTACT_FIELDS = {"email", "phone", "wechat", "contact", "address"}
REASON_CODES = {
    "SKILL_MATCH",
    "AVAILABILITY_MATCH",
    "GOAL_MATCH",
    "LOCATION_MATCH",
    "INSUFFICIENT_INFORMATION",
    "PREFERENCE_MISMATCH",
    "UNAVAILABLE",
}


class DelegationError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def _fail(code: str, message: str, status_code: int = 400) -> NoReturn:
    raise DelegationError(code, message, status_code)


class DelegationCreate(BaseModel):
    purpose: Literal["FIT_CHECK", "COLLABORATION_CHECK"] = "FIT_CHECK"
    allowed_disclosure_fields: list[str] = Field(min_length=1, max_length=10)
    max_rounds: int = Field(default=2, ge=1, le=5)
    token_budget: int = Field(default=2000, ge=100, le=20_000)
    cost_budget: float = Field(default=0.05, ge=0, le=5)
    ttl_minutes: int = Field(default=30, ge=1, le=1440)


class DelegationResult(BaseModel):
    decision: Literal["FIT", "NOT_FIT", "ASK_USER", "FAILED"]
    reason_codes: list[str] = Field(default_factory=list, max_length=20)
    questions_for_owner: list[str] = Field(default_factory=list, max_length=5)
    disclosed_fields: list[str] = Field(default_factory=list, max_length=10)
    owner_acknowledged: bool = False
    estimated_cost: float = Field(default=0, ge=0, le=5)

    @model_validator(mode="after")
    def validate_shape(self) -> DelegationResult:
        if self.decision == "ASK_USER" and not self.questions_for_owner:
            raise ValueError("ASK_USER requires questions_for_owner")
        if any(len(question) > 500 for question in self.questions_for_owner):
            raise ValueError("Question is too long")
        unknown = set(self.reason_codes) - REASON_CODES
        if unknown:
            raise ValueError(f"Unknown reason codes: {sorted(unknown)}")
        return self


class DelegationPublic(BaseModel):
    id: uuid.UUID
    request_id: uuid.UUID
    candidate_id: uuid.UUID
    community_id: uuid.UUID
    requester_agent_owner_id: uuid.UUID
    recipient_agent_owner_id: uuid.UUID
    purpose: str
    allowed_disclosure_fields: list[str]
    status: str
    max_rounds: int
    current_round: int
    token_budget: int
    tokens_used: int
    cost_budget: float
    cost_used: float
    expires_at: datetime
    created_at: datetime
    completed_at: datetime | None
    version: int


class DelegationRoundPublic(BaseModel):
    id: uuid.UUID
    delegation_id: uuid.UUID
    round_no: int
    actor_id: uuid.UUID
    input_hash: str
    result: dict[str, object]
    token_count: int
    estimated_cost: float
    created_at: datetime


def _canonical_hash(value: dict[str, object]) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def create_delegation(
    session: Session,
    *,
    requester_id: uuid.UUID,
    match_run_id: uuid.UUID,
    candidate_id: uuid.UUID,
    idempotency_key: str,
    data: DelegationCreate,
) -> tuple[AgentDelegation, bool]:
    previous = session.exec(
        select(AgentDelegation).where(
            AgentDelegation.requester_agent_owner_id == requester_id,
            AgentDelegation.idempotency_key == idempotency_key,
        )
    ).first()
    if previous:
        same = (
            previous.candidate_id == candidate_id
            and previous.purpose == data.purpose
            and previous.allowed_disclosure_fields
            == sorted(set(data.allowed_disclosure_fields))
        )
        if not same:
            _fail("IDEMPOTENCY_CONFLICT", "Idempotency-Key already used", 409)
        return previous, False
    run = session.get(MatchRun, match_run_id)
    candidate = session.get(MatchCandidate, candidate_id)
    if (
        not run
        or run.owner_id != requester_id
        or not candidate
        or candidate.match_run_id != run.id
    ):
        _fail("CANDIDATE_NOT_FOUND", "Match candidate not found", 404)
    request = session.get(DemandRequest, run.request_id)
    offer = session.get(Offer, candidate.offer_id)
    if (
        not request
        or not request.community_id
        or not offer
        or offer.community_id != request.community_id
        or not active_membership_for(session, request.community_id, requester_id)
        or not active_membership_for(
            session, request.community_id, candidate.candidate_owner_id
        )
    ):
        _fail("CANDIDATE_NOT_FOUND", "Match candidate not found", 404)
    requested_fields = set(data.allowed_disclosure_fields)
    if requested_fields & PROHIBITED_CONTACT_FIELDS:
        _fail(
            "CONTACT_DISCLOSURE_REQUIRES_APPROVAL",
            "Contact fields require a separate approved action",
            409,
        )
    if not requested_fields <= DISCLOSABLE_FIELDS:
        _fail("DISCLOSURE_FIELD_FORBIDDEN", "Disclosure field is not supported", 409)
    if offer.projection_id:
        projection = session.get(CommunityProfileProjection, offer.projection_id)
        if (
            not projection
            or projection.status != "PUBLISHED"
            or not requested_fields <= set(projection.shared_fields)
        ):
            _fail(
                "DISCLOSURE_NOT_CONSENTED",
                "Candidate has not consented to these disclosure fields",
                409,
            )
    elif requested_fields:
        _fail(
            "DISCLOSURE_NOT_CONSENTED",
            "Candidate has no published community profile projection",
            409,
        )
    delegation = AgentDelegation(
        request_id=request.id,
        candidate_id=candidate.id,
        community_id=request.community_id,
        requester_agent_owner_id=requester_id,
        recipient_agent_owner_id=candidate.candidate_owner_id,
        idempotency_key=idempotency_key,
        purpose=data.purpose,
        allowed_disclosure_fields=sorted(requested_fields),
        request_payload={
            "goal": request.goal,
            "required_tags": request.required_tags,
            "optional_tags": request.optional_tags,
            "request_version": request.version,
            "candidate_evidence": candidate.evidence_snapshot,
        },
        max_rounds=data.max_rounds,
        token_budget=data.token_budget,
        cost_budget=data.cost_budget,
        expires_at=utc_now() + timedelta(minutes=data.ttl_minutes),
    )
    session.add(delegation)
    session.flush()
    session.add(
        OutboxEvent(
            aggregate_type="agent_delegation",
            aggregate_id=delegation.id,
            event_type="delegation.created",
            payload={
                "delegation_id": str(delegation.id),
                "community_id": str(delegation.community_id),
                "recipient_id": str(delegation.recipient_agent_owner_id),
            },
        )
    )
    session.commit()
    session.refresh(delegation)
    return delegation, True


def get_delegation(
    session: Session, *, delegation_id: uuid.UUID, actor_id: uuid.UUID
) -> AgentDelegation:
    delegation = session.get(AgentDelegation, delegation_id)
    if not delegation or actor_id not in {
        delegation.requester_agent_owner_id,
        delegation.recipient_agent_owner_id,
    }:
        _fail("DELEGATION_NOT_FOUND", "Delegation not found", 404)
    return delegation


def submit_delegation_result(
    session: Session,
    *,
    delegation_id: uuid.UUID,
    actor_id: uuid.UUID,
    data: DelegationResult,
) -> AgentDelegation:
    delegation = get_delegation(session, delegation_id=delegation_id, actor_id=actor_id)
    if actor_id != delegation.recipient_agent_owner_id:
        _fail("DELEGATION_NOT_FOUND", "Delegation not found", 404)
    now = datetime.now(UTC)
    expires_at = delegation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if now >= expires_at:
        delegation.status = "EXPIRED"
        delegation.completed_at = now
        delegation.version += 1
        session.add(delegation)
        session.commit()
        _fail("DELEGATION_EXPIRED", "Delegation expired", 409)
    if delegation.status not in {"PENDING", "ASK_USER"}:
        _fail("DELEGATION_COMPLETED", "Delegation is already complete", 409)
    if delegation.status == "ASK_USER" and not data.owner_acknowledged:
        _fail("OWNER_CONFIRMATION_REQUIRED", "Owner confirmation is required", 409)
    if delegation.current_round >= delegation.max_rounds:
        _fail("DELEGATION_ROUND_LIMIT", "Maximum rounds reached", 409)
    disclosed = set(data.disclosed_fields)
    if not disclosed <= set(delegation.allowed_disclosure_fields):
        _fail(
            "DISCLOSURE_SCOPE_EXPANDED",
            "Result attempted to expand disclosure scope",
            409,
        )
    result_payload = data.model_dump(mode="json")
    token_count = max(1, len(json.dumps(result_payload, ensure_ascii=False)) // 4)
    if delegation.tokens_used + token_count > delegation.token_budget:
        _fail("DELEGATION_TOKEN_BUDGET", "Token budget exceeded", 409)
    if delegation.cost_used + data.estimated_cost > delegation.cost_budget:
        _fail("DELEGATION_COST_BUDGET", "Cost budget exceeded", 409)

    next_round = delegation.current_round + 1
    round_record = AgentDelegationRound(
        delegation_id=delegation.id,
        round_no=next_round,
        actor_id=actor_id,
        input_hash=_canonical_hash(delegation.request_payload),
        result=result_payload,
        token_count=token_count,
        estimated_cost=data.estimated_cost,
    )
    delegation.current_round = next_round
    delegation.tokens_used += token_count
    delegation.cost_used += data.estimated_cost
    delegation.version += 1
    if data.decision == "ASK_USER":
        delegation.status = "ASK_USER"
    else:
        delegation.status = data.decision
        delegation.completed_at = now
    session.add(round_record)
    session.add(delegation)
    session.add(
        OutboxEvent(
            aggregate_type="agent_delegation",
            aggregate_id=delegation.id,
            event_type="delegation.round.completed",
            payload={
                "delegation_id": str(delegation.id),
                "round_no": next_round,
                "status": delegation.status,
            },
        )
    )
    session.commit()
    session.refresh(delegation)
    return delegation


def list_delegation_rounds(
    session: Session, *, delegation_id: uuid.UUID, actor_id: uuid.UUID
) -> list[AgentDelegationRound]:
    delegation = get_delegation(session, delegation_id=delegation_id, actor_id=actor_id)
    return list(
        session.exec(
            select(AgentDelegationRound)
            .where(AgentDelegationRound.delegation_id == delegation.id)
            .order_by(col(AgentDelegationRound.round_no))
        ).all()
    )
