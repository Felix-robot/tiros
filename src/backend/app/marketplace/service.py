import hashlib
import json
import math
import re
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from app.agent.models import (
    Circle,
    CircleMembership,
    Connection,
    ConnectionMessage,
    DemandRequest,
    InteractionEvent,
    MatchCandidate,
    MatchRun,
    MatchRunEvent,
    ModelInferenceMetric,
    Offer,
    OutboxEvent,
    Profile,
    RequestPatchProposal,
    RequestVersion,
    UserBlock,
    VisibilityPolicy,
    utc_now,
)
from app.community.models import CommunityProfileProjection
from app.community.policy import active_membership_for
from app.community.privacy import can_invite_user, can_recommend_user
from app.learning.features import rule_score
from app.learning.inference import predict_score, select_ranking_strategy
from app.marketplace.schemas import OfferCreate, RequestCreate
from app.messaging.contacts import ensure_contact
from app.messaging.service import ensure_direct_conversation
from app.models import User
from app.search.providers import search_providers
from app.search.service import (
    EmbeddingProvider,
    HashingEmbeddingProvider,
    ModelServiceUnavailable,
    Reranker,
    dense_recall,
    encode_with_fallback,
    ensure_offer_embeddings,
    offer_document,
    ranks_by_score,
    request_query,
    weighted_rrf,
)


class DomainError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def normalized_tags(values: list[str]) -> list[str]:
    return list(
        dict.fromkeys(value.strip().lower() for value in values if value.strip())
    )


def payload_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def request_snapshot(request: DemandRequest) -> dict[str, Any]:
    return {
        "id": str(request.id),
        "community_id": str(request.community_id) if request.community_id else None,
        "request_type": request.request_type,
        "execution_scope": request.execution_scope,
        "intent_version": request.intent_version,
        "version": request.version,
        "status": request.status,
        "raw_text": request.raw_text,
        "goal": request.goal,
        "required_tags": request.required_tags,
        "optional_tags": request.optional_tags,
        "location": request.location,
        "remote_allowed": request.remote_allowed,
        "visibility_scope": request.visibility_scope,
        "circle_ids": request.circle_ids,
        "structured_data": request.structured_data,
        "expires_at": request.expires_at.isoformat() if request.expires_at else None,
    }


def record_request_version(
    session: Session, request: DemandRequest, change_type: str
) -> None:
    exists = session.exec(
        select(RequestVersion).where(
            RequestVersion.request_id == request.id,
            RequestVersion.version == request.version,
        )
    ).first()
    if not exists:
        session.add(
            RequestVersion(
                request_id=request.id,
                owner_id=request.owner_id,
                version=request.version,
                snapshot=request_snapshot(request),
                change_type=change_type,
            )
        )


def _assert_circle_ids_owned(
    session: Session, owner_id: uuid.UUID, circle_ids: list[str]
) -> None:
    if not circle_ids:
        return
    parsed = [uuid.UUID(item) for item in circle_ids]
    owned = session.exec(
        select(Circle.id).where(Circle.owner_id == owner_id, col(Circle.id).in_(parsed))
    ).all()
    if len(set(owned)) != len(set(parsed)):
        raise DomainError(
            "CIRCLE_NOT_OWNED",
            "All selected circles must belong to the current user",
            403,
        )


def _sync_visibility_policy(
    session: Session,
    *,
    owner_id: uuid.UUID,
    resource_type: str,
    resource_id: uuid.UUID,
    scope: str,
    circle_ids: list[str],
) -> None:
    policy = session.exec(
        select(VisibilityPolicy).where(
            VisibilityPolicy.owner_id == owner_id,
            VisibilityPolicy.resource_type == resource_type,
            VisibilityPolicy.resource_id == resource_id,
            VisibilityPolicy.field_name == "*",
        )
    ).first()
    if policy is None:
        policy = VisibilityPolicy(
            owner_id=owner_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )
    policy.scope = scope
    policy.circle_ids = circle_ids
    session.add(policy)


def get_or_create_profile(session: Session, owner_id: uuid.UUID) -> Profile:
    profile = session.exec(select(Profile).where(Profile.owner_id == owner_id)).first()
    if profile is not None:
        return profile
    # 新用户首次打开页面时，前端会并发发出好几个请求，都走到这里；
    # 用保存点插入，撞到唯一约束说明别的请求已经建好，回头再读一次即可。
    try:
        with session.begin_nested():
            session.add(Profile(owner_id=owner_id))
    except IntegrityError:
        pass
    session.commit()
    return session.exec(select(Profile).where(Profile.owner_id == owner_id)).one()


def create_offer(
    session: Session,
    owner_id: uuid.UUID,
    data: OfferCreate,
    idempotency_key: str,
) -> tuple[Offer, bool]:
    digest = payload_hash(data.model_dump(mode="json"))
    existing = session.exec(
        select(Offer).where(
            Offer.owner_id == owner_id, Offer.idempotency_key == idempotency_key
        )
    ).first()
    if existing:
        if existing.payload_hash != digest:
            raise DomainError(
                "IDEMPOTENCY_CONFLICT",
                "Idempotency-Key was already used with a different payload",
                409,
            )
        return existing, False
    circle_ids = [str(item) for item in data.circle_ids]
    _assert_circle_ids_owned(session, owner_id, circle_ids)
    if data.community_id:
        if not active_membership_for(session, data.community_id, owner_id):
            raise DomainError("COMMUNITY_NOT_FOUND", "Community not found", 404)
        if data.visibility_scope != "COMMUNITY":
            raise DomainError(
                "COMMUNITY_VISIBILITY_REQUIRED",
                "Community capabilities must use COMMUNITY visibility",
                409,
            )
    elif data.visibility_scope == "COMMUNITY":
        raise DomainError(
            "COMMUNITY_REQUIRED", "COMMUNITY visibility requires a community", 409
        )
    if data.projection_id:
        projection = session.get(CommunityProfileProjection, data.projection_id)
        if (
            not projection
            or projection.user_id != owner_id
            or projection.community_id != data.community_id
            or projection.status != "PUBLISHED"
        ):
            raise DomainError(
                "PROFILE_PROJECTION_NOT_FOUND",
                "Community profile projection not found",
                404,
            )
    offer = Offer(
        owner_id=owner_id,
        community_id=data.community_id,
        kind=data.kind,
        source=data.source,
        projection_id=data.projection_id,
        idempotency_key=idempotency_key,
        payload_hash=digest,
        title=data.title,
        description=data.description,
        tags=normalized_tags(data.tags),
        location=data.location,
        remote_allowed=data.remote_allowed,
        availability=data.availability,
        capacity=data.capacity,
        visibility_scope=data.visibility_scope,
        circle_ids=circle_ids,
        expires_at=data.expires_at,
    )
    session.add(offer)
    session.flush()
    _sync_visibility_policy(
        session,
        owner_id=owner_id,
        resource_type="offer",
        resource_id=offer.id,
        scope=offer.visibility_scope,
        circle_ids=offer.circle_ids,
    )
    session.add(
        OutboxEvent(
            aggregate_type="offer",
            aggregate_id=offer.id,
            event_type="OFFER_CREATED",
            payload={"offer_id": str(offer.id), "version": offer.version},
        )
    )
    session.commit()
    session.refresh(offer)
    return offer, True


def create_request(
    session: Session,
    owner_id: uuid.UUID,
    data: RequestCreate,
    idempotency_key: str,
) -> tuple[DemandRequest, bool]:
    digest = payload_hash(data.model_dump(mode="json"))
    existing = session.exec(
        select(DemandRequest).where(
            DemandRequest.owner_id == owner_id,
            DemandRequest.idempotency_key == idempotency_key,
        )
    ).first()
    if existing:
        if existing.payload_hash != digest:
            raise DomainError(
                "IDEMPOTENCY_CONFLICT",
                "Idempotency-Key was already used with a different payload",
                409,
            )
        return existing, False
    circle_ids = [str(item) for item in data.circle_ids]
    _assert_circle_ids_owned(session, owner_id, circle_ids)
    if data.community_id and not active_membership_for(
        session, data.community_id, owner_id
    ):
        raise DomainError("COMMUNITY_NOT_FOUND", "Community not found", 404)
    if data.execution_scope != "LEGACY" and not data.community_id:
        raise DomainError(
            "COMMUNITY_REQUIRED", "Scoped searches require a community", 409
        )
    request = DemandRequest(
        owner_id=owner_id,
        community_id=data.community_id,
        request_type=data.request_type,
        execution_scope=data.execution_scope,
        intent_version=data.intent_version,
        idempotency_key=idempotency_key,
        payload_hash=digest,
        raw_text=data.raw_text,
        goal=data.goal,
        required_tags=normalized_tags(data.required_tags),
        optional_tags=normalized_tags(data.optional_tags),
        location=data.location,
        remote_allowed=data.remote_allowed,
        visibility_scope=data.visibility_scope,
        circle_ids=circle_ids,
        expires_at=data.expires_at,
        structured_data=data.model_dump(mode="json"),
    )
    session.add(request)
    session.flush()
    record_request_version(session, request, "CREATED")
    _sync_visibility_policy(
        session,
        owner_id=owner_id,
        resource_type="request",
        resource_id=request.id,
        scope=request.visibility_scope,
        circle_ids=request.circle_ids,
    )
    session.add(
        OutboxEvent(
            aggregate_type="demand_request",
            aggregate_id=request.id,
            event_type="REQUEST_CREATED",
            payload={"request_id": str(request.id), "version": request.version},
        )
    )
    session.commit()
    session.refresh(request)
    return request, True


def _tokenize(text: str) -> set[str]:
    lowered = text.lower()
    latin = set(re.findall(r"[a-z0-9][a-z0-9_+#.-]*", lowered))
    cjk_chunks = re.findall(r"[\u3400-\u9fff]+", lowered)
    cjk = {
        chunk[index : index + 2]
        for chunk in cjk_chunks
        for index in range(max(1, len(chunk) - 1))
        if chunk[index : index + 2]
    }
    return latin | cjk


def _active_circle_ids(session: Session, user_id: uuid.UUID) -> set[str]:
    rows = session.exec(
        select(CircleMembership.circle_id).where(
            CircleMembership.user_id == user_id,
            CircleMembership.status == "ACTIVE",
        )
    ).all()
    return {str(item) for item in rows}


def is_offer_visible(session: Session, offer: Offer, viewer_id: uuid.UUID) -> bool:
    if offer.owner_id == viewer_id:
        return True
    if offer.community_id:
        if not active_membership_for(session, offer.community_id, viewer_id):
            return False
        if not active_membership_for(session, offer.community_id, offer.owner_id):
            return False
        if offer.projection_id:
            projection = session.get(CommunityProfileProjection, offer.projection_id)
            if not projection or projection.status != "PUBLISHED":
                return False
        return offer.visibility_scope == "COMMUNITY"
    policy = session.exec(
        select(VisibilityPolicy).where(
            VisibilityPolicy.resource_type == "offer",
            VisibilityPolicy.resource_id == offer.id,
            VisibilityPolicy.field_name == "*",
        )
    ).first()
    scope = policy.scope if policy else offer.visibility_scope
    circle_ids = set(policy.circle_ids if policy else offer.circle_ids)
    if scope == "PUBLIC":
        return True
    if scope == "SELECTED_CIRCLES":
        return bool(circle_ids & _active_circle_ids(session, viewer_id))
    return False


def validate_offer_activation(
    session: Session, offer: Offer, owner_id: uuid.UUID
) -> None:
    if offer.community_id and not active_membership_for(
        session, offer.community_id, owner_id
    ):
        raise DomainError("COMMUNITY_NOT_FOUND", "Community not found", 404)
    if offer.projection_id:
        projection = session.get(CommunityProfileProjection, offer.projection_id)
        if (
            not projection
            or projection.user_id != owner_id
            or projection.community_id != offer.community_id
            or projection.status != "PUBLISHED"
        ):
            raise DomainError(
                "PROFILE_PROJECTION_NOT_FOUND",
                "Community profile projection not found",
                409,
            )


def _blocked(session: Session, left: uuid.UUID, right: uuid.UUID) -> bool:
    return (
        session.exec(
            select(UserBlock.id).where(
                ((UserBlock.blocker_id == left) & (UserBlock.blocked_id == right))
                | ((UserBlock.blocker_id == right) & (UserBlock.blocked_id == left))
            )
        ).first()
        is not None
    )


def validate_offer_eligibility(
    session: Session,
    request: DemandRequest,
    offer: Offer,
    *,
    now: datetime | None = None,
) -> None:
    now = now or datetime.now(UTC)
    if request.status != "OPEN":
        raise DomainError("REQUEST_NOT_OPEN", "Only OPEN requests can be matched", 409)
    if request.expires_at and request.expires_at <= now:
        raise DomainError("REQUEST_EXPIRED", "Request has expired", 409)
    if offer.owner_id == request.owner_id:
        raise DomainError("SELF_MATCH_FORBIDDEN", "Own offers are not candidates", 403)
    if request.community_id:
        if offer.community_id != request.community_id:
            raise DomainError(
                "OFFER_OUTSIDE_COMMUNITY", "Offer is outside the request community", 403
            )
        if not active_membership_for(
            session, request.community_id, request.owner_id
        ):
            raise DomainError("COMMUNITY_NOT_FOUND", "Community not found", 404)
    if offer.status != "ACTIVE" or offer.capacity <= 0:
        raise DomainError("OFFER_UNAVAILABLE", "Offer is not available", 409)
    reserved = session.exec(
        select(func.count())
        .select_from(Connection)
        .where(
            Connection.offer_id == offer.id,
            col(Connection.status).in_(["PENDING", "ACCEPTED"]),
        )
    ).one()
    if reserved >= offer.capacity:
        raise DomainError("OFFER_CAPACITY_FULL", "Offer capacity is full", 409)
    if offer.expires_at and offer.expires_at <= now:
        raise DomainError("OFFER_EXPIRED", "Offer has expired", 409)
    if _blocked(session, request.owner_id, offer.owner_id):
        raise DomainError("USER_BLOCKED", "Users are blocked", 403)
    if not can_recommend_user(session, offer.owner_id):
        raise DomainError("RECOMMENDATION_DISABLED", "Owner does not allow recommendations", 403)
    if not can_invite_user(session, request.owner_id, offer.owner_id):
        raise DomainError("INVITATION_NOT_ALLOWED", "Owner does not accept this invitation", 403)
    if not is_offer_visible(session, offer, request.owner_id):
        raise DomainError("OFFER_NOT_VISIBLE", "Offer is not visible", 403)
    if request.location and not (request.remote_allowed and offer.remote_allowed):
        if (
            not offer.location
            or offer.location.casefold() != request.location.casefold()
        ):
            raise DomainError(
                "LOCATION_MISMATCH", "Location constraint is not met", 409
            )
    required = set(normalized_tags(request.required_tags))
    if required and not required.issubset(set(normalized_tags(offer.tags))):
        raise DomainError("REQUIRED_TAG_MISMATCH", "Required tags are not met", 409)
    excluded_tags = set(
        normalized_tags(request.structured_data.get("excluded_tags", []))
    )
    if excluded_tags & set(normalized_tags(offer.tags)):
        raise DomainError("EXCLUDED_TAG_MATCH", "Offer contains an excluded tag", 409)
    haystack = f"{offer.title} {offer.description or ''}".casefold()
    excluded_phrases = request.structured_data.get("excluded_phrases", [])
    if any(str(phrase).casefold() in haystack for phrase in excluded_phrases):
        raise DomainError(
            "EXCLUDED_PHRASE_MATCH", "Offer contains an excluded phrase", 409
        )


def candidate_currently_visible(
    session: Session, candidate: MatchCandidate, requester_id: uuid.UUID,
) -> bool:
    offer = session.get(Offer, candidate.offer_id)
    return bool(
        offer and offer.owner_id == candidate.candidate_owner_id
        and can_recommend_user(session, offer.owner_id)
        and can_invite_user(session, requester_id, offer.owner_id)
        and not _blocked(session, requester_id, offer.owner_id)
        and is_offer_visible(session, offer, requester_id)
    )


def candidate_currently_invitable(
    session: Session, candidate: MatchCandidate, requester_id: uuid.UUID,
) -> bool:
    run = session.get(MatchRun, candidate.match_run_id)
    request = session.get(DemandRequest, run.request_id) if run else None
    offer = session.get(Offer, candidate.offer_id)
    if not run or run.owner_id != requester_id or not request or not offer:
        return False
    try:
        validate_offer_eligibility(session, request, offer)
    except DomainError:
        return False
    return True


def propose_request_patch(
    session: Session,
    *,
    request: DemandRequest,
    owner_id: uuid.UUID,
    feedback: str,
) -> RequestPatchProposal:
    if request.owner_id != owner_id:
        raise DomainError("REQUEST_NOT_FOUND", "Request not found", 404)
    normalized = feedback.strip()
    patch: dict[str, Any] = {}
    structured = dict(request.structured_data)
    excluded_tags = list(structured.get("excluded_tags", []))
    excluded_phrases = list(structured.get("excluded_phrases", []))
    negative_patterns = (
        ("市场", "market"),
        ("营销", "marketing"),
        ("全职创业", "全职创业"),
        ("创业", "创业"),
    )
    if any(marker in normalized for marker in ("不要", "不想", "太偏", "排除")):
        for marker, canonical in negative_patterns:
            if marker in normalized:
                if canonical in {"market", "marketing"}:
                    excluded_tags.append(canonical)
                else:
                    excluded_phrases.append(canonical)
    if "远程" in normalized:
        patch["remote_allowed"] = "不要远程" not in normalized
    if not patch and not excluded_tags and not excluded_phrases:
        patch["goal"] = f"{request.goal}；偏好调整：{normalized}"[:500]
    structured["excluded_tags"] = normalized_tags(excluded_tags)
    structured["excluded_phrases"] = list(dict.fromkeys(excluded_phrases))
    structured["latest_feedback"] = normalized
    patch["structured_data"] = structured
    proposal = RequestPatchProposal(
        owner_id=owner_id,
        request_id=request.id,
        base_version=request.version,
        feedback_text=normalized,
        patch=patch,
    )
    session.add(proposal)
    session.commit()
    session.refresh(proposal)
    return proposal


def decide_request_patch(
    session: Session,
    *,
    proposal: RequestPatchProposal,
    owner_id: uuid.UUID,
    approved: bool,
) -> tuple[DemandRequest | None, MatchRun | None]:
    if proposal.owner_id != owner_id:
        raise DomainError("REQUEST_PATCH_NOT_FOUND", "Request patch not found", 404)
    if proposal.status != "PENDING":
        raise DomainError(
            "REQUEST_PATCH_ALREADY_DECIDED", "Request patch is no longer pending", 409
        )
    request = session.get(DemandRequest, proposal.request_id)
    if not request or request.owner_id != owner_id:
        raise DomainError("REQUEST_NOT_FOUND", "Request not found", 404)
    if request.version != proposal.base_version:
        raise DomainError(
            "REQUEST_VERSION_CHANGED", "Request changed after feedback proposal", 409
        )
    proposal.status = "APPROVED" if approved else "REJECTED"
    proposal.decided_at = utc_now()
    session.add(proposal)
    if not approved:
        session.commit()
        return None, None
    request.sqlmodel_update(proposal.patch)
    request.version += 1
    request.updated_at = utc_now()
    session.add(request)
    record_request_version(session, request, "CONVERSATIONAL_PATCH")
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
    match_run, _ = run_matching(
        session,
        request_id=request.id,
        owner_id=owner_id,
        idempotency_key=f"request-patch:{proposal.id}:match",
    )
    return request, match_run


MATCH_CONFIG: dict[str, Any] = {
    "algorithm": "hybrid-rrf-mmr-v3.0.0",
    "rrf": {
        "k": 60,
        "weights": {"TAG": 1.3, "LEXICAL": 1.0, "DENSE": 1.2, "CIRCLE": 0.6},
        "max_union_candidates": 300,
    },
    "recall_limit_per_source": 100,
    "rerank_limit": 80,
    "weights": {
        "rrf": 0.30,
        "semantic_forward": 0.25,
        "required_tag_ratio": 0.20,
        "optional_tag_ratio": 0.10,
        "keyword_ratio": 0.10,
        "freshness": 0.05,
    },
    "permission_filter_before_scoring": True,
    "exposure": {"window_days": 7, "cap": 20, "cooldown_after": 3},
    "diversity": {"method": "greedy-mmr", "lambda": 0.85, "one_offer_per_owner": True},
}


def _exposure_counts(
    session: Session, offers: list[Offer], now: datetime
) -> tuple[Counter[uuid.UUID], Counter[uuid.UUID]]:
    offer_ids = [offer.id for offer in offers]
    if not offer_ids:
        return Counter(), Counter()
    since = now - timedelta(days=int(MATCH_CONFIG["exposure"]["window_days"]))
    events = session.exec(
        select(InteractionEvent).where(
            col(InteractionEvent.offer_id).in_(offer_ids),
            InteractionEvent.occurred_at >= since,
            col(InteractionEvent.event_type).in_(["RESULT_EXPOSED", "INVITATION_SENT"]),
        )
    ).all()
    exposures: Counter[uuid.UUID] = Counter()
    invitations: Counter[uuid.UUID] = Counter()
    for event in events:
        if event.offer_id is None:
            continue
        if event.event_type == "RESULT_EXPOSED":
            exposures[event.offer_id] += 1
        else:
            invitations[event.offer_id] += 1
    return exposures, invitations


def _similarity(left: Offer, right: Offer) -> float:
    left_tags = set(normalized_tags(left.tags))
    right_tags = set(normalized_tags(right.tags))
    tag_union = left_tags | right_tags
    tag_similarity = len(left_tags & right_tags) / len(tag_union) if tag_union else 0.0
    location_similarity = float(bool(left.location and left.location == right.location))
    circles_left = set(left.circle_ids)
    circles_right = set(right.circle_ids)
    circle_union = circles_left | circles_right
    circle_similarity = (
        len(circles_left & circles_right) / len(circle_union) if circle_union else 0.0
    )
    return 0.7 * tag_similarity + 0.2 * location_similarity + 0.1 * circle_similarity


def _diversify(
    rows: list[
        tuple[float, str, Offer, dict[str, Any], list[str], list[dict[str, str]]]
    ],
    *,
    now: datetime,
) -> list[tuple[float, str, Offer, dict[str, Any], list[str], list[dict[str, str]]]]:
    if not rows:
        return []
    remaining = list(rows)
    selected: list[
        tuple[float, str, Offer, dict[str, Any], list[str], list[dict[str, str]]]
    ] = []
    selected_owners: set[uuid.UUID] = set()
    maximum = max(row[0] for row in rows) or 1.0
    diversity_lambda = float(MATCH_CONFIG["diversity"]["lambda"])
    while remaining:
        choices = [row for row in remaining if row[2].owner_id not in selected_owners]
        if not choices:
            break

        def mmr(
            row: tuple[
                float, str, Offer, dict[str, Any], list[str], list[dict[str, str]]
            ],
        ) -> tuple[float, str]:
            relevance = row[0] / maximum
            redundancy = max(
                (_similarity(row[2], item[2]) for item in selected), default=0.0
            )
            exploration = 0.03 if (now - row[2].created_at).days <= 7 else 0.0
            return (
                diversity_lambda * relevance
                - (1 - diversity_lambda) * redundancy
                + exploration,
                row[1],
            )

        chosen = max(choices, key=mmr)
        selected.append(chosen)
        selected_owners.add(chosen[2].owner_id)
        remaining.remove(chosen)
    return selected


def _match_event(
    session: Session,
    run: MatchRun,
    event_type: str,
    payload: dict[str, Any] | None = None,
) -> None:
    count = session.exec(
        select(func.count())
        .select_from(MatchRunEvent)
        .where(MatchRunEvent.match_run_id == run.id)
    ).one()
    session.add(
        MatchRunEvent(
            match_run_id=run.id,
            seq=count + 1,
            event_type=event_type,
            payload=payload or {"status": run.status},
        )
    )


def run_matching(
    session: Session,
    *,
    request_id: uuid.UUID,
    owner_id: uuid.UUID,
    idempotency_key: str,
    embedding_provider: EmbeddingProvider | None = None,
    reranker: Reranker | None = None,
) -> tuple[MatchRun, bool]:
    if embedding_provider is None or reranker is None:
        default_embedding, default_reranker = search_providers()
        embedding_provider = embedding_provider or default_embedding
        reranker = reranker or default_reranker
    existing = session.exec(
        select(MatchRun).where(
            MatchRun.owner_id == owner_id,
            MatchRun.idempotency_key == idempotency_key,
        )
    ).first()
    if existing:
        if existing.request_id != request_id:
            raise DomainError(
                "IDEMPOTENCY_CONFLICT",
                "Idempotency-Key was already used for another request",
                409,
            )
        return existing, False
    request = session.get(DemandRequest, request_id)
    if not request or request.owner_id != owner_id:
        raise DomainError("REQUEST_NOT_FOUND", "Request not found", 404)
    if request.status != "OPEN":
        raise DomainError("REQUEST_NOT_OPEN", "Only OPEN requests can be matched", 409)
    now = utc_now()
    ranking_decision = select_ranking_strategy(session, owner_id)
    run = MatchRun(
        request_id=request.id,
        request_version=request.version,
        owner_id=owner_id,
        idempotency_key=idempotency_key,
        status="FILTERING",
        algorithm_version=(
            f"lambdarank:{ranking_decision.model.version}"
            if ranking_decision.use_model and ranking_decision.model
            else MATCH_CONFIG["algorithm"]
        ),
        request_snapshot=request_snapshot(request),
        config_snapshot=MATCH_CONFIG,
    )
    session.add(run)
    session.flush()
    _match_event(session, run, "match.run.started")

    # Security boundary: only offers passing every permission and hard constraint
    # enter the scoring loop below.
    eligible: list[Offer] = []
    for offer in session.exec(
        select(Offer).where(Offer.status == "ACTIVE").order_by(col(Offer.id))
    ).all():
        try:
            validate_offer_eligibility(session, request, offer, now=now)
        except DomainError:
            continue
        eligible.append(offer)
    exposures, invitations = _exposure_counts(session, eligible, now)
    exposure_config = MATCH_CONFIG["exposure"]
    before_exposure_control = len(eligible)
    eligible = [
        offer
        for offer in eligible
        if exposures[offer.id] < int(exposure_config["cap"])
        and not (
            exposures[offer.id] >= int(exposure_config["cooldown_after"])
            and invitations[offer.id] == 0
        )
    ]
    _match_event(
        session,
        run,
        "match.run.filtered",
        {
            "eligible_count": len(eligible),
            "exposure_controlled_count": before_exposure_control - len(eligible),
            "status": run.status,
        },
    )

    run.status = "RECALLING"
    request_tokens = _tokenize(f"{request.raw_text} {request.goal}")
    required = set(normalized_tags(request.required_tags))
    optional = set(normalized_tags(request.optional_tags))
    offer_by_id = {offer.id: offer for offer in eligible}
    lexical_scores: dict[uuid.UUID, float] = {}
    tag_scores: dict[uuid.UUID, float] = {}
    circle_scores: dict[uuid.UUID, float] = {}
    base_features: dict[uuid.UUID, dict[str, Any]] = {}
    base_reasons: dict[uuid.UUID, list[dict[str, str]]] = {}
    # Tiros: the owner's public personal page (tags, three boards when PUBLIC,
    # confirmed+PUBLIC insights) is part of what an offer "says" about them.
    from app.persona.service import matching_profile_text

    owner_signals: dict[uuid.UUID, tuple[set[str], str]] = {}
    for offer in eligible:
        if offer.owner_id not in owner_signals:
            owner_signals[offer.owner_id] = matching_profile_text(
                session, offer.owner_id
            )
    for offer in eligible:
        offer_tags = set(normalized_tags(offer.tags))
        persona_tags, persona_text = owner_signals[offer.owner_id]
        offer_tokens = (
            _tokenize(f"{offer.title} {offer.description or ''} {persona_text}")
            | offer_tags
            | persona_tags
        )
        required_ratio = len(required & offer_tags) / len(required) if required else 1.0
        optional_ratio = len(optional & offer_tags) / len(optional) if optional else 0.0
        keyword_hits = sorted(request_tokens & offer_tokens)
        # Personal tags beyond the 3 featured ones are not visible to every
        # requester (产品文档 5), so they score but are never named in reasons.
        shown_hits = [hit for hit in keyword_hits if hit not in persona_tags or hit in offer_tags]
        keyword_ratio = (
            min(1.0, len(keyword_hits) / max(1, min(8, len(request_tokens))))
            if request_tokens
            else 0.0
        )
        reasons: list[dict[str, str]] = []
        if required & offer_tags:
            reasons.append(
                {
                    "code": "REQUIRED_TAG_MATCH",
                    "text": f"满足必选标签：{', '.join(sorted(required & offer_tags))}",
                }
            )
        if optional & offer_tags:
            reasons.append(
                {
                    "code": "OPTIONAL_TAG_MATCH",
                    "text": f"匹配偏好标签：{', '.join(sorted(optional & offer_tags))}",
                }
            )
        if shown_hits:
            reasons.append(
                {
                    "code": "KEYWORD_MATCH",
                    "text": f"文本关键词匹配：{', '.join(shown_hits[:5])}",
                }
            )
        freshness = max(0.0, 1.0 - (now - offer.updated_at).days / 90)
        base_features[offer.id] = {
            "required_tag_ratio": required_ratio,
            "optional_tag_ratio": optional_ratio,
            "keyword_ratio": keyword_ratio,
            "freshness": freshness,
            "exposure_penalty": min(
                0.20,
                exposures[offer.id] / max(1, int(exposure_config["cap"])) * 0.20,
            ),
        }
        base_reasons[offer.id] = reasons
        tag_scores[offer.id] = required_ratio + optional_ratio * 0.5
        lexical_scores[offer.id] = keyword_ratio
        if set(request.circle_ids) & set(offer.circle_ids):
            circle_scores[offer.id] = 1.0

    offer_vectors, embedding_model, embedding_fallback = ensure_offer_embeddings(
        session, eligible, provider=embedding_provider
    )
    query_call = encode_with_fallback(
        session,
        [request_query(request_snapshot(request))],
        embedding_provider,
        HashingEmbeddingProvider(),
    )
    query_vector = query_call.values[0]
    recall_limit = int(MATCH_CONFIG["recall_limit_per_source"])
    dense_scores = (
        dense_recall(
            session,
            query_vector=query_vector,
            eligible_ids=list(offer_vectors),
            model_version=embedding_model,
            limit=recall_limit,
        )
        if query_call.model_version == embedding_model
        else {}
    )
    ranked_sources = {
        "TAG": ranks_by_score(tag_scores.items())[:recall_limit],
        "LEXICAL": ranks_by_score(lexical_scores.items())[:recall_limit],
        "DENSE": ranks_by_score(dense_scores.items())[:recall_limit],
        "CIRCLE": ranks_by_score(circle_scores.items())[:recall_limit],
    }
    # Zero-score sources are not recall hits; exact lexical/tag hits remain in
    # the union even if dense retrieval is degraded or unavailable.
    ranked_sources["TAG"] = [
        item for item in ranked_sources["TAG"] if tag_scores[item] > 0
    ]
    ranked_sources["LEXICAL"] = [
        item for item in ranked_sources["LEXICAL"] if lexical_scores[item] > 0
    ]
    ranked_sources["DENSE"] = [
        item for item in ranked_sources["DENSE"] if dense_scores[item] > 0
    ]
    fused = weighted_rrf(
        ranked_sources,
        MATCH_CONFIG["rrf"]["weights"],
        k=int(MATCH_CONFIG["rrf"]["k"]),
        limit=int(MATCH_CONFIG["rrf"]["max_union_candidates"]),
    )
    max_rrf = max((row[1] for row in fused), default=1.0)
    _match_event(
        session,
        run,
        "match.run.recalled",
        {
            "union_count": len(fused),
            "embedding_model": embedding_model,
            "embedding_fallback": embedding_fallback or query_call.fallback_used,
        },
    )

    run.status = "RERANKING"
    rerank_scores: dict[uuid.UUID, float] = {}
    reranker_fallback = reranker is None
    if reranker and fused:
        started = datetime.now(UTC)
        rerank_rows = fused[: int(MATCH_CONFIG["rerank_limit"])]
        try:
            values = reranker.score(
                request_query(request_snapshot(request)),
                [offer_document(offer_by_id[row[0]]) for row in rerank_rows],
            )
            rerank_scores = {
                row[0]: max(0.0, min(1.0, value))
                for row, value in zip(rerank_rows, values, strict=True)
            }
            status = "SUCCEEDED"
            error_code = None
            reranker_fallback = False
        except Exception as exc:
            if bool(getattr(reranker, "required", False)):
                raise ModelServiceUnavailable(
                    "Required reranker service unavailable"
                ) from exc
            status = "FALLBACK"
            error_code = type(exc).__name__
            reranker_fallback = True
        session.add(
            ModelInferenceMetric(
                model_type="RERANKER",
                model_version=reranker.model_version,
                status=status,
                latency_ms=int((datetime.now(UTC) - started).total_seconds() * 1000),
                batch_size=max(1, len(rerank_rows)),
                fallback_used=reranker_fallback,
                error_code=error_code,
            )
        )

    scored: list[
        tuple[float, str, Offer, dict[str, Any], list[str], list[dict[str, str]]]
    ] = []
    weights = MATCH_CONFIG["weights"]
    model_error: str | None = None
    for offer_id, rrf_score, sources in fused:
        offer = offer_by_id[offer_id]
        features = {
            **base_features[offer_id],
            "semantic_forward": rerank_scores.get(
                offer_id, dense_scores.get(offer_id, 0.0)
            ),
            "rrf": rrf_score / max_rrf if max_rrf else 0.0,
            "reranker_missing": offer_id not in rerank_scores,
        }
        deterministic_score = rule_score(features, weights)
        features["rule_score"] = deterministic_score
        score = deterministic_score
        if ranking_decision.use_model and ranking_decision.model:
            try:
                raw_model_score = predict_score(ranking_decision.model, features)
                score = 1.0 / (1.0 + math.exp(-raw_model_score))
                features["model_score"] = score
            except Exception as exc:
                model_error = type(exc).__name__
        reasons = list(base_reasons[offer_id])
        if "DENSE" in sources:
            reasons.append(
                {
                    "code": "SEMANTIC_MATCH",
                    "text": "语义表达与需求相近",
                }
            )
        scored.append((score, str(offer.id), offer, features, sources, reasons))
    if model_error:
        run.algorithm_version = MATCH_CONFIG["algorithm"]
        scored = [
            (
                float(features["rule_score"]),
                stable_id,
                offer,
                {**features, "model_score": None},
                sources,
                reasons,
            )
            for _, stable_id, offer, features, sources, reasons in scored
        ]
    scored.sort(key=lambda item: (-item[0], item[1]))
    scored = _diversify(scored, now=now)
    for rank, (score, _, offer, features, sources, reasons) in enumerate(scored, 1):
        session.add(
            MatchCandidate(
                match_run_id=run.id,
                offer_id=offer.id,
                candidate_owner_id=offer.owner_id,
                rank=rank,
                sources=sources,
                features=features,
                score=score,
                reasons=reasons,
                evidence_snapshot={
                    "offer_id": str(offer.id),
                    "owner_id": str(offer.owner_id),
                    "title": offer.title,
                    "description": offer.description,
                    "tags": offer.tags,
                    "location": offer.location,
                    "visibility_scope": offer.visibility_scope,
                    "offer_version": offer.version,
                },
            )
        )
    run.candidate_count = len(scored)
    run.config_snapshot = {
        **MATCH_CONFIG,
        "embedding_model": embedding_model,
        "embedding_fallback": embedding_fallback or query_call.fallback_used,
        "reranker_model": reranker.model_version if reranker else None,
        "reranker_fallback": reranker_fallback,
        "ranking_variant": (
            "MODEL_ERROR_FALLBACK" if model_error else ranking_decision.variant
        ),
        "ranking_model_id": (
            str(ranking_decision.model.id) if ranking_decision.model else None
        ),
        "ranking_deployment_version": ranking_decision.deployment_version,
        "ranking_model_error": model_error,
    }
    run.status = "COMPLETED"
    run.completed_at = utc_now()
    session.add(run)
    _match_event(
        session,
        run,
        "match.run.completed",
        {"candidate_count": len(scored), "status": run.status},
    )
    session.add(
        InteractionEvent(
            actor_id=owner_id,
            idempotency_key=f"match-run:{run.id}:completed",
            event_type="MATCH_RUN_COMPLETED",
            request_id=request.id,
            match_run_id=run.id,
            payload={
                "candidate_count": len(scored),
                "algorithm": run.algorithm_version,
            },
        )
    )
    session.commit()
    session.refresh(run)
    return run, True


def record_match_exposures(
    session: Session,
    *,
    run_id: uuid.UUID,
    owner_id: uuid.UUID,
    items: list[tuple[uuid.UUID, int]],
    idempotency_key: str,
) -> int:
    run = session.get(MatchRun, run_id)
    if not run or run.owner_id != owner_id:
        raise DomainError("MATCH_RUN_NOT_FOUND", "Match run not found", 404)
    candidate_ids = [candidate_id for candidate_id, _ in items]
    candidates = session.exec(
        select(MatchCandidate).where(
            MatchCandidate.match_run_id == run.id,
            col(MatchCandidate.id).in_(candidate_ids),
        )
    ).all()
    by_id = {candidate.id: candidate for candidate in candidates}
    if len(by_id) != len(set(candidate_ids)):
        raise DomainError("CANDIDATE_NOT_FOUND", "Match candidate not found", 404)
    created = 0
    for candidate_id, position in items:
        event_key = f"{idempotency_key}:{candidate_id}"
        existing = session.exec(
            select(InteractionEvent).where(
                InteractionEvent.actor_id == owner_id,
                InteractionEvent.idempotency_key == event_key,
            )
        ).first()
        if existing:
            if (
                existing.match_run_id != run.id
                or existing.payload.get("position") != position
            ):
                raise DomainError(
                    "IDEMPOTENCY_CONFLICT",
                    "Idempotency-Key was reused with different exposure data",
                    409,
                )
            continue
        candidate = by_id[candidate_id]
        if not candidate_currently_visible(session, candidate, owner_id):
            raise DomainError("CANDIDATE_NOT_FOUND", "Match candidate not found", 404)
        session.add(
            InteractionEvent(
                actor_id=owner_id,
                idempotency_key=event_key,
                event_type="RESULT_EXPOSED",
                request_id=run.request_id,
                offer_id=candidate.offer_id,
                match_run_id=run.id,
                candidate_id=candidate.id,
                payload={
                    "position": position,
                    "algorithm_version": run.algorithm_version,
                    "ranking_variant": run.config_snapshot.get(
                        "ranking_variant", "RULES"
                    ),
                    "ranking_model_id": run.config_snapshot.get("ranking_model_id"),
                },
            )
        )
        created += 1
    session.commit()
    return created


def create_connection(
    session: Session,
    *,
    requester_id: uuid.UUID,
    request_id: uuid.UUID,
    match_run_id: uuid.UUID,
    candidate_id: uuid.UUID,
    initial_message: str,
    idempotency_key: str,
) -> tuple[Connection, bool]:
    existing = session.exec(
        select(Connection).where(
            Connection.requester_id == requester_id,
            Connection.idempotency_key == idempotency_key,
        )
    ).first()
    if existing:
        same = (
            existing.request_id == request_id
            and existing.match_run_id == match_run_id
            and existing.candidate_id == candidate_id
            and existing.initial_message == initial_message
        )
        if not same:
            raise DomainError(
                "IDEMPOTENCY_CONFLICT",
                "Idempotency-Key was already used with a different invitation",
                409,
            )
        return existing, False
    request = session.get(DemandRequest, request_id)
    run = session.get(MatchRun, match_run_id)
    candidate = session.get(MatchCandidate, candidate_id)
    if not request or request.owner_id != requester_id:
        raise DomainError("REQUEST_NOT_FOUND", "Request not found", 404)
    if not run or run.owner_id != requester_id or run.request_id != request.id:
        raise DomainError("MATCH_RUN_NOT_FOUND", "Match run not found", 404)
    if not candidate or candidate.match_run_id != run.id:
        raise DomainError("CANDIDATE_NOT_FOUND", "Match candidate not found", 404)
    offer = session.get(Offer, candidate.offer_id)
    if not offer:
        raise DomainError("OFFER_NOT_FOUND", "Offer not found", 404)
    # A saved candidate is evidence, never authorization. Recheck all current state.
    validate_offer_eligibility(session, request, offer)
    connection = Connection(
        community_id=request.community_id,
        request_id=request.id,
        offer_id=offer.id,
        match_run_id=run.id,
        candidate_id=candidate.id,
        requester_id=requester_id,
        recipient_id=offer.owner_id,
        idempotency_key=idempotency_key,
        initial_message=initial_message,
    )
    session.add(connection)
    session.add(
        InteractionEvent(
            actor_id=requester_id,
            idempotency_key=f"connection:{connection.id}:invited",
            event_type="INVITATION_SENT",
            request_id=request.id,
            offer_id=offer.id,
            match_run_id=run.id,
            candidate_id=candidate.id,
            connection_id=connection.id,
            payload={"connection_id": str(connection.id)},
        )
    )
    session.add(
        OutboxEvent(
            aggregate_type="connection",
            aggregate_id=connection.id,
            event_type="INVITATION_SENT",
            payload={
                "connection_id": str(connection.id),
                "recipient_id": str(connection.recipient_id),
            },
        )
    )
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        duplicate = session.exec(
            select(Connection).where(
                Connection.request_id == request_id,
                Connection.offer_id == offer.id,
                Connection.requester_id == requester_id,
            )
        ).first()
        if duplicate:
            return duplicate, False
        raise
    session.refresh(connection)
    return connection, True


def transition_connection(
    session: Session,
    *,
    connection: Connection,
    actor_id: uuid.UUID,
    target: str,
    idempotency_key: str,
    commit: bool = True,
) -> Connection:
    if connection.recipient_id != actor_id:
        raise DomainError("CONNECTION_NOT_FOUND", "Connection not found", 404)
    if target not in {"ACCEPTED", "DECLINED"}:
        raise DomainError("INVALID_CONNECTION_STATE", "Invalid target state")
    if connection.status == target:
        return connection
    if connection.status != "PENDING":
        raise DomainError(
            "INVALID_CONNECTION_STATE",
            f"Connection in {connection.status} cannot become {target}",
            409,
        )
    existing_event = session.exec(
        select(InteractionEvent).where(
            InteractionEvent.actor_id == actor_id,
            InteractionEvent.idempotency_key == idempotency_key,
        )
    ).first()
    if existing_event:
        if existing_event.connection_id != connection.id:
            raise DomainError(
                "IDEMPOTENCY_CONFLICT", "Idempotency-Key already used", 409
            )
        return connection
    connection.status = target
    connection.updated_at = utc_now()
    session.add(connection)
    session.add(
        InteractionEvent(
            actor_id=actor_id,
            idempotency_key=idempotency_key,
            event_type=f"INVITATION_{target}",
            request_id=connection.request_id,
            offer_id=connection.offer_id,
            match_run_id=connection.match_run_id,
            candidate_id=connection.candidate_id,
            connection_id=connection.id,
        )
    )
    if target == "ACCEPTED":
        ensure_direct_conversation(session, connection)
        ensure_contact(
            session,
            requester_id=connection.requester_id,
            recipient_id=connection.recipient_id,
        )
    session.add(
        OutboxEvent(
            aggregate_type="connection",
            aggregate_id=connection.id,
            event_type=f"introduction.{target.lower()}",
            payload={
                "connection_id": str(connection.id),
                "community_id": (
                    str(connection.community_id) if connection.community_id else None
                ),
            },
        )
    )
    if commit:
        session.commit()
        session.refresh(connection)
    return connection


def send_connection_message(
    session: Session,
    *,
    connection: Connection,
    sender_id: uuid.UUID,
    client_message_id: uuid.UUID,
    body: str,
) -> ConnectionMessage:
    existing_query = select(ConnectionMessage).where(
        ConnectionMessage.connection_id == connection.id,
        ConnectionMessage.sender_id == sender_id,
        ConnectionMessage.client_message_id == client_message_id,
    )

    def existing_message() -> ConnectionMessage | None:
        existing = session.exec(existing_query).first()
        if existing and existing.body != body:
            raise DomainError("IDEMPOTENCY_CONFLICT", "Message ID already used", 409)
        return existing

    existing = existing_message()
    if existing:
        return existing
    if _blocked(session, connection.requester_id, connection.recipient_id):
        raise DomainError("CHAT_UNAVAILABLE", "Chat unavailable", 409)
    if connection.status == "PENDING" and sender_id == connection.recipient_id:
        transition_connection(
            session,
            connection=connection,
            actor_id=sender_id,
            target="ACCEPTED",
            idempotency_key=f"connection:{connection.id}:first-reply",
            commit=False,
        )
    elif connection.status != "ACCEPTED":
        raise DomainError("CHAT_NOT_OPEN", "Chat is not open for another message", 409)

    message = ConnectionMessage(
        connection_id=connection.id,
        sender_id=sender_id,
        client_message_id=client_message_id,
        body=body,
    )
    connection.updated_at = message.created_at
    session.add(connection)
    session.add(message)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = existing_message()
        if existing:
            return existing
        raise
    session.refresh(message)
    return message


def assert_user_exists(session: Session, user_id: uuid.UUID) -> None:
    if session.get(User, user_id) is None:
        raise DomainError("USER_NOT_FOUND", "User not found", 404)
