"""Deterministic pilot data for demos and ranking-pipeline tests.

This module is deliberately opt-in and refuses to run outside development.  The
rows are marked as synthetic so they can never be confused with real product
signals when production training data becomes available.
"""

import logging
import os
import uuid
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta

from sqlmodel import Session, select

from app.agent.models import (
    Connection,
    DemandRequest,
    InteractionEvent,
    MatchCandidate,
    MatchRun,
    Offer,
    Profile,
    RequestVersion,
    VisibilityPolicy,
    utc_now,
)
from app.core.config import settings
from app.core.db import engine
from app.core.security import get_password_hash
from app.learning.features import feature_record
from app.marketplace.service import MATCH_CONFIG, request_snapshot
from app.models import User

logger = logging.getLogger(__name__)

SYNTHETIC_MARKER = "synthetic-pilot-v1"
SYNTHETIC_DOMAIN = "synthetic.invalid"
_NAMESPACE = uuid.UUID("f7698198-450e-45d8-8d69-6ea865928bf0")


@dataclass(frozen=True)
class SyntheticSeedResult:
    created: bool
    users: int
    offers: int
    requests: int
    match_runs: int
    candidates: int
    events: int


def _id(name: str) -> uuid.UUID:
    return uuid.uuid5(_NAMESPACE, name)


def _features(relevance: int) -> dict[str, float]:
    ratio = relevance / 3
    return feature_record(
        {
            "required_tag_ratio": 1.0 if relevance >= 2 else 0.0,
            "optional_tag_ratio": ratio,
            "keyword_ratio": ratio,
            "freshness": 0.9,
            "exposure_penalty": 0.0,
            "semantic_forward": ratio,
            "rrf": 0.2 + ratio * 0.8,
            "reranker_missing": 1.0,
        }
    )


def seed_synthetic_data(
    session: Session, *, allow: bool = False, scenario_count: int = 6
) -> SyntheticSeedResult:
    """Create an idempotent, clearly labelled miniature pilot dataset."""
    if not allow:
        raise RuntimeError("Synthetic data creation requires explicit opt-in")
    if scenario_count < 3:
        raise ValueError("At least three scenarios are required for useful evaluation")

    sentinel = session.exec(
        select(User).where(User.email == f"requester-00@{SYNTHETIC_DOMAIN}")
    ).first()
    if sentinel:
        return SyntheticSeedResult(False, 0, 0, 0, 0, 0, 0)

    now = utc_now()
    password_hash = get_password_hash("SyntheticOnly-NotForProduction-2026!")
    provider_specs = (
        ("数据科学顾问", ["python", "数据分析", "指标体系"]),
        ("全栈产品工程师", ["fastapi", "react", "产品开发"]),
        ("用户研究与设计顾问", ["用户研究", "产品设计", "远程"]),
        ("增长与内容顾问", ["内容策略", "中英文", "增长"]),
    )
    providers: list[User] = []
    offers: list[Offer] = []
    for index, (title, tags) in enumerate(provider_specs):
        user = User(
            id=_id(f"provider:{index}"),
            email=f"provider-{index:02d}@{SYNTHETIC_DOMAIN}",
            full_name=f"模拟服务方 {index + 1}",
            hashed_password=password_hash,
        )
        offer = Offer(
            id=_id(f"offer:{index}"),
            owner_id=user.id,
            idempotency_key=f"{SYNTHETIC_MARKER}:offer:{index}",
            title=title,
            description=f"用于 Demo 的模拟 Offer：{title}，不代表真实用户或真实服务。",
            tags=tags,
            location="线上",
            remote_allowed=True,
            availability={"synthetic": True, "weekdays": True},
            capacity=100,
            status="ACTIVE",
            visibility_scope="PUBLIC",
            created_at=now - timedelta(days=30 - index),
            updated_at=now - timedelta(days=30 - index),
        )
        session.add(user)
        session.flush()
        session.add(
            Profile(
                id=_id(f"profile:{index}"),
                owner_id=user.id,
                headline=title,
                bio="仅用于测试的模拟画像。",
                skills=tags,
                location="线上",
            )
        )
        session.add(offer)
        session.flush()
        session.add(
            VisibilityPolicy(
                id=_id(f"offer-policy:{index}"),
                owner_id=user.id,
                resource_type="offer",
                resource_id=offer.id,
                scope="PUBLIC",
            )
        )
        providers.append(user)
        offers.append(offer)

    event_count = 0
    candidate_count = 0
    for scenario in range(scenario_count):
        requester = User(
            id=_id(f"requester:{scenario}"),
            email=f"requester-{scenario:02d}@{SYNTHETIC_DOMAIN}",
            full_name=f"模拟需求方 {scenario + 1}",
            hashed_password=password_hash,
        )
        request = DemandRequest(
            id=_id(f"request:{scenario}"),
            owner_id=requester.id,
            idempotency_key=f"{SYNTHETIC_MARKER}:request:{scenario}",
            status="OPEN",
            raw_text=f"模拟需求 {scenario + 1}：寻找能远程协作的专业伙伴",
            goal=f"完成第 {scenario + 1} 个测试项目",
            required_tags=[],
            optional_tags=provider_specs[scenario % len(provider_specs)][1],
            location="线上",
            remote_allowed=True,
            visibility_scope="PRIVATE",
            structured_data={
                "synthetic": True,
                "dataset": SYNTHETIC_MARKER,
                "request_type": ("PROJECT", "CONSULTING", "TALENT")[scenario % 3],
            },
            confirmed_at=now - timedelta(days=20 - scenario),
            created_at=now - timedelta(days=20 - scenario),
            updated_at=now - timedelta(days=20 - scenario),
        )
        run = MatchRun(
            id=_id(f"run:{scenario}"),
            request_id=request.id,
            request_version=request.version,
            owner_id=requester.id,
            idempotency_key=f"{SYNTHETIC_MARKER}:run:{scenario}",
            status="COMPLETED",
            algorithm_version="synthetic-rules-v1",
            request_snapshot=request_snapshot(request),
            config_snapshot=deepcopy(MATCH_CONFIG),
            candidate_count=len(offers),
            created_at=now - timedelta(days=20 - scenario),
            completed_at=now - timedelta(days=20 - scenario, minutes=-1),
        )
        session.add(requester)
        session.flush()
        session.add(request)
        session.flush()
        session.add(
            RequestVersion(
                id=_id(f"request-version:{scenario}"),
                request_id=request.id,
                owner_id=requester.id,
                version=1,
                snapshot=request_snapshot(request),
                change_type="SYNTHETIC_SEED",
                created_at=request.created_at,
            )
        )
        session.add(run)
        session.flush()

        ordered_offers = (
            offers[scenario % len(offers) :] + offers[: scenario % len(offers)]
        )
        for rank, offer in enumerate(ordered_offers, start=1):
            relevance = max(0, 4 - rank)
            candidate = MatchCandidate(
                id=_id(f"candidate:{scenario}:{rank}"),
                match_run_id=run.id,
                offer_id=offer.id,
                candidate_owner_id=offer.owner_id,
                rank=rank,
                sources=["SYNTHETIC", "RULES"],
                features=_features(relevance),
                score=max(0.01, relevance / 3),
                reasons=[{"code": "SYNTHETIC", "text": "模拟匹配理由"}],
                evidence_snapshot={
                    "synthetic": True,
                    "dataset": SYNTHETIC_MARKER,
                    "title": offer.title,
                    "offer_version": offer.version,
                },
                created_at=run.created_at,
            )
            session.add(candidate)
            session.flush()
            session.add(
                InteractionEvent(
                    id=_id(f"exposure:{scenario}:{rank}"),
                    actor_id=requester.id,
                    idempotency_key=f"{SYNTHETIC_MARKER}:exposure:{scenario}:{rank}",
                    event_type="RESULT_EXPOSED",
                    request_id=request.id,
                    offer_id=offer.id,
                    match_run_id=run.id,
                    candidate_id=candidate.id,
                    payload={"position": rank, "synthetic": True},
                    occurred_at=run.created_at + timedelta(minutes=2),
                )
            )
            candidate_count += 1
            event_count += 1

            if rank > 2:
                continue
            connection = Connection(
                id=_id(f"connection:{scenario}:{rank}"),
                request_id=request.id,
                offer_id=offer.id,
                match_run_id=run.id,
                candidate_id=candidate.id,
                requester_id=requester.id,
                recipient_id=offer.owner_id,
                idempotency_key=f"{SYNTHETIC_MARKER}:connection:{scenario}:{rank}",
                status="ACCEPTED" if rank == 1 else "DECLINED",
                initial_message="这是模拟邀请，不会发送给真实用户。",
                created_at=run.created_at + timedelta(minutes=3),
                updated_at=run.created_at + timedelta(minutes=4),
            )
            session.add(connection)
            for event_type, actor_id, minute in (
                ("INVITATION_SENT", requester.id, 3),
                (
                    "INVITATION_ACCEPTED" if rank == 1 else "INVITATION_DECLINED",
                    offer.owner_id,
                    4,
                ),
            ):
                session.add(
                    InteractionEvent(
                        id=_id(f"{event_type}:{scenario}:{rank}"),
                        actor_id=actor_id,
                        idempotency_key=f"{SYNTHETIC_MARKER}:{event_type}:{scenario}:{rank}",
                        event_type=event_type,
                        request_id=request.id,
                        offer_id=offer.id,
                        match_run_id=run.id,
                        candidate_id=candidate.id,
                        connection_id=connection.id,
                        payload={"synthetic": True},
                        occurred_at=run.created_at + timedelta(minutes=minute),
                    )
                )
                event_count += 1
            if rank == 1:
                session.add(
                    InteractionEvent(
                        id=_id(f"outcome:{scenario}:{rank}"),
                        actor_id=requester.id,
                        idempotency_key=f"{SYNTHETIC_MARKER}:outcome:{scenario}:{rank}",
                        event_type="OUTCOME_REPORTED",
                        request_id=request.id,
                        offer_id=offer.id,
                        match_run_id=run.id,
                        candidate_id=candidate.id,
                        connection_id=connection.id,
                        payload={"outcome": "SUCCESS", "synthetic": True},
                        occurred_at=run.created_at + timedelta(days=2),
                    )
                )
                event_count += 1

    session.commit()
    return SyntheticSeedResult(
        True,
        users=scenario_count + len(providers),
        offers=len(offers),
        requests=scenario_count,
        match_runs=scenario_count,
        candidates=candidate_count,
        events=event_count,
    )


def main() -> None:
    if settings.FASTAPI_ENV != "development":
        raise RuntimeError("Synthetic data may only be seeded in development")
    allow = os.getenv("ALLOW_SYNTHETIC_DATA", "").casefold() == "true"
    with Session(engine) as session:
        result = seed_synthetic_data(session, allow=allow)
    logger.info("Synthetic seed result: %s", result)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
