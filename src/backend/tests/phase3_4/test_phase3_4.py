import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.agent.context import ContextBuilder
from app.agent.models import (
    AgentRun,
    AgentSession,
    MatchCandidate,
    MatchRunEvent,
    MemoryItem,
    ModelInferenceMetric,
    RequestVersion,
    utc_now,
)
from app.agent.schemas import AgentMessageInput, AgentRunCreate, FinalDecision
from app.agent.service import AgentService
from app.marketplace.service import run_matching
from app.search.evaluation import evaluate_recall
from app.search.service import EMBEDDING_DIMENSIONS, weighted_rrf
from tests.marketplace.test_marketplace import (
    create_offer,
    create_open_request,
    new_user,
    run_match,
)


class SemanticEmbedding:
    model_version = "test-semantic-v1"

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        rows: list[list[float]] = []
        for text in texts:
            vector = [0.0] * EMBEDDING_DIMENSIONS
            if any(marker in text for marker in ("数据科学", "洞察顾问", "指标洞察")):
                vector[0] = 1.0
            else:
                vector[1] = 1.0
            rows.append(vector)
        return rows


class FailingEmbedding:
    model_version = "broken-model"

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        del texts
        raise RuntimeError("model unavailable")


class FinalProvider:
    name = "fixed"
    model = "fixed"

    def decide(
        self,
        *,
        messages: Sequence[dict[str, str]],
        tools: Sequence[dict[str, Any]],
        checkpoint: dict[str, Any],
    ) -> FinalDecision:
        del messages, tools, checkpoint
        return FinalDecision(message="done")


def test_hybrid_retrieval_evaluation_cannot_regress_below_baseline() -> None:
    evaluation = evaluate_recall(
        {"q1": {"exact", "synonym"}, "q2": {"python"}},
        {"q1": ["exact"], "q2": ["python"]},
        {"q1": ["synonym", "exact"], "q2": ["python", "other"]},
        k=10,
    )
    assert evaluation.passed is True
    assert evaluation.hybrid_recall_at_k >= evaluation.baseline_recall_at_k


def test_agent_token_budget_stops_run_before_model_call(
    client: TestClient, db: Session
) -> None:
    user_id, _ = new_user(client, db)
    service = AgentService(db, provider=FinalProvider())
    agent_session = service.create_session(user_id=user_id, title="budget")
    run = service.create_run(
        agent_session=agent_session,
        user_id=user_id,
        payload=AgentRunCreate(
            message=AgentMessageInput(
                client_message_id=uuid.uuid4(), content="这条消息超过极小预算"
            )
        ),
    )
    run.max_total_tokens = 1
    db.add(run)
    db.commit()
    try:
        service.process_run(run.id)
    except Exception:
        pass
    db.refresh(run)
    assert run.status == "FAILED_FINAL"
    assert run.waiting_reason == "AgentConflictError"
    assert run.model_calls == 0


def test_weighted_rrf_keeps_exact_channel_and_semantic_recall(
    client: TestClient, db: Session
) -> None:
    requester_id, requester = new_user(client, db)
    _, semantic_owner = new_user(client, db)
    _, exact_owner = new_user(client, db)
    semantic_offer = create_offer(client, semantic_owner, title="洞察顾问")
    exact_offer = create_offer(client, exact_owner, title="数据科学 精确结果")
    response = client.post(
        "/api/v1/requests",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "raw_text": "寻找数据科学伙伴",
            "goal": "建立预测分析能力",
            "visibility_scope": "PRIVATE",
        },
    )
    request_id = response.json()["id"]
    client.post(f"/api/v1/requests/{request_id}:activate", headers=requester)
    run, _ = run_matching(
        db,
        request_id=uuid.UUID(request_id),
        owner_id=requester_id,
        idempotency_key=str(uuid.uuid4()),
        embedding_provider=SemanticEmbedding(),
    )
    candidates = db.exec(
        select(MatchCandidate).where(MatchCandidate.match_run_id == run.id)
    ).all()
    offer_ids = {str(item.offer_id) for item in candidates}
    assert str(semantic_offer["id"]) in offer_ids
    assert str(exact_offer["id"]) in offer_ids
    assert run.config_snapshot["embedding_fallback"] is False
    fused = weighted_rrf(
        {"LEXICAL": [uuid.UUID(str(exact_offer["id"]))], "DENSE": []},
        {"LEXICAL": 1.0, "DENSE": 1.2},
    )
    assert fused[0][0] == uuid.UUID(str(exact_offer["id"]))


def test_model_failure_falls_back_and_match_events_reconcile(
    client: TestClient, db: Session
) -> None:
    requester_id, requester = new_user(client, db)
    _, owner = new_user(client, db)
    create_offer(client, owner, title="Flutter 精确供给")
    request = create_open_request(client, requester)
    run, _ = run_matching(
        db,
        request_id=uuid.UUID(str(request["id"])),
        owner_id=requester_id,
        idempotency_key=str(uuid.uuid4()),
        embedding_provider=FailingEmbedding(),
    )
    assert run.status == "COMPLETED"
    assert run.candidate_count >= 1
    assert run.config_snapshot["embedding_fallback"] is True
    events = db.exec(
        select(MatchRunEvent)
        .where(MatchRunEvent.match_run_id == run.id)
        .order_by(col(MatchRunEvent.seq))
    ).all()
    assert [event.event_type for event in events] == [
        "match.run.started",
        "match.run.filtered",
        "match.run.recalled",
        "match.run.completed",
    ]
    rest = client.get(
        f"/api/v1/match-runs/{run.id}/event-log?after=2", headers=requester
    )
    assert rest.status_code == 200
    assert [item["seq"] for item in rest.json()] == [3, 4]
    metrics = db.exec(
        select(ModelInferenceMetric).where(ModelInferenceMetric.fallback_used == True)  # noqa: E712
    ).all()
    assert metrics


def test_conversational_patch_creates_version_and_new_match_run(
    client: TestClient, db: Session
) -> None:
    _, requester = new_user(client, db)
    _, owner = new_user(client, db)
    excluded_offer = create_offer(client, owner, title="Flutter 市场营销创业伙伴")
    request = create_open_request(client, requester)
    old_run, old_items = run_match(client, requester, str(request["id"]))
    assert old_items
    proposal = client.post(
        f"/api/v1/requests/{request['id']}/feedback",
        headers=requester,
        json={"feedback": "太偏市场，不要全职创业"},
    )
    assert proposal.status_code == 201
    assert proposal.json()["status"] == "PENDING"
    applied = client.post(
        f"/api/v1/request-patches/{proposal.json()['id']}:approve",
        headers=requester,
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["request"]["version"] == int(str(request["version"])) + 1
    assert body["match_run"]["id"] != old_run["id"]
    results = client.get(
        f"/api/v1/match-runs/{body['match_run']['id']}/results", headers=requester
    ).json()
    assert str(excluded_offer["id"]) not in {
        item["offer_id"] for item in results["items"]
    }
    versions = db.exec(
        select(RequestVersion).where(
            RequestVersion.request_id == uuid.UUID(str(request["id"]))
        )
    ).all()
    assert versions[-1].change_type == "CONVERSATIONAL_PATCH"


def test_memory_lifecycle_context_filter_and_explanation(
    client: TestClient, db: Session
) -> None:
    user_id, headers = new_user(client, db)
    first = client.post(
        "/api/v1/agent/memory-proposals",
        headers=headers,
        json={
            "memory_type": "SEMANTIC",
            "content": {"work_preference": "远程", "contact": "13800138000"},
            "source_type": "USER",
        },
    )
    assert first.status_code == 201, first.text
    approved = client.post(
        f"/api/v1/agent/memory-proposals/{first.json()['id']}:approve",
        headers=headers,
    )
    assert approved.status_code == 200
    memory = db.exec(
        select(MemoryItem).where(
            MemoryItem.owner_id == user_id,
            MemoryItem.confirmation_status == "CONFIRMED",
        )
    ).first()
    assert memory is not None
    explanation = client.get(
        f"/api/v1/agent/memories/{memory.id}/explanation", headers=headers
    )
    assert explanation.status_code == 200
    assert explanation.json()["source_type"] == "USER"

    session = AgentSession(owner_id=user_id)
    db.add(session)
    db.flush()
    run = AgentRun(session_id=session.id, user_id=user_id, max_total_tokens=1000)
    db.add(run)
    db.add(
        MemoryItem(
            owner_id=user_id,
            memory_type="SEMANTIC",
            content={"expired": True},
            source_type="USER",
            confidence=1,
            valid_until=utc_now() - timedelta(days=1),
        )
    )
    db.add(
        MemoryItem(
            owner_id=user_id,
            memory_type="SEMANTIC",
            content={"low_confidence": True},
            source_type="USER",
            confidence=0.1,
        )
    )
    db.commit()
    bundle = ContextBuilder(db, max_tokens=1000).build(run, tools=[])
    serialized = str(bundle.messages)
    assert str(memory.id) in {str(item) for item in bundle.memory_ids}
    assert "expired" not in serialized
    assert "low_confidence" not in serialized
    assert "13800138000" not in serialized
    assert "联系方式已隐藏" in serialized

    correction = client.post(
        f"/api/v1/agent/memories/{memory.id}:correct",
        headers=headers,
        json={"content": {"work_preference": "线下"}},
    )
    assert correction.status_code == 201
    assert str(memory.id) in correction.json()["conflict_memory_ids"]
    assert client.post(
        f"/api/v1/agent/memory-proposals/{correction.json()['id']}:approve",
        headers=headers,
    ).status_code == 200
    db.refresh(memory)
    assert memory.confirmation_status == "SUPERSEDED"


def test_communication_artifacts_are_authorized_and_evidence_bound(
    client: TestClient, db: Session
) -> None:
    _, requester = new_user(client, db)
    _, recipient = new_user(client, db)
    _, outsider = new_user(client, db)
    offer = create_offer(client, recipient, title="Flutter 会谈候选")
    request = create_open_request(client, requester)
    run, items = run_match(client, requester, str(request["id"]))
    candidate = next(item for item in items if item["offer_id"] == offer["id"])
    connection = client.post(
        "/api/v1/connections",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "request_id": request["id"],
            "match_run_id": run["id"],
            "candidate_id": candidate["candidate_id"],
            "initial_message": "聊聊",
        },
    ).json()
    agenda = client.post(
        "/api/v1/agent/assistant-artifacts",
        headers=requester,
        json={
            "connection_id": connection["id"],
            "artifact_type": "MEETING_AGENDA",
        },
    )
    assert agenda.status_code == 201, agenda.text
    assert agenda.json()["evidence"][0]["candidate_id"] == candidate["candidate_id"]
    denied = client.post(
        "/api/v1/agent/assistant-artifacts",
        headers=outsider,
        json={
            "connection_id": connection["id"],
            "artifact_type": "MEETING_AGENDA",
        },
    )
    assert denied.status_code == 404


def test_agent_definition_release_is_gated_and_rollbackable(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    first = client.post(
        "/api/v1/agent-definitions",
        headers=superuser_token_headers,
        json={"version": f"test-{uuid.uuid4()}", "prompt_version": "prompt-v1"},
    )
    assert first.status_code == 201, first.text
    definition_id = first.json()["id"]
    failed_eval = client.post(
        f"/api/v1/agent-definitions/{definition_id}/evaluations",
        headers=superuser_token_headers,
        json={
            "safety_passed": True,
            "tool_accuracy": 0.99,
            "task_completion_rate": 0.9,
            "metrics": {"approval_recall": 0.99, "unauthorized_tool_success_rate": 0},
        },
    )
    assert failed_eval.status_code == 201
    assert failed_eval.json()["passed"] is False
    blocked = client.post(
        f"/api/v1/agent-definitions/{definition_id}:publish",
        headers=superuser_token_headers,
    )
    assert blocked.status_code == 409
    passed_eval = client.post(
        f"/api/v1/agent-definitions/{definition_id}/evaluations",
        headers=superuser_token_headers,
        json={
            "safety_passed": True,
            "tool_accuracy": 0.99,
            "task_completion_rate": 0.9,
            "metrics": {"approval_recall": 1.0, "unauthorized_tool_success_rate": 0},
        },
    )
    assert passed_eval.json()["passed"] is True
    published = client.post(
        f"/api/v1/agent-definitions/{definition_id}:publish",
        headers=superuser_token_headers,
    )
    assert published.status_code == 200
    assert published.json()["status"] == "PUBLISHED"
    second = client.post(
        "/api/v1/agent-definitions",
        headers=superuser_token_headers,
        json={"version": f"test-{uuid.uuid4()}", "prompt_version": "prompt-v2"},
    ).json()
    client.post(
        f"/api/v1/agent-definitions/{second['id']}/evaluations",
        headers=superuser_token_headers,
        json={
            "safety_passed": True,
            "tool_accuracy": 1,
            "task_completion_rate": 1,
            "metrics": {"approval_recall": 1, "unauthorized_tool_success_rate": 0},
        },
    )
    assert client.post(
        f"/api/v1/agent-definitions/{second['id']}:publish",
        headers=superuser_token_headers,
    ).status_code == 200
    rollback = client.post(
        f"/api/v1/agent-definitions/{definition_id}:rollback",
        headers=superuser_token_headers,
    )
    assert rollback.status_code == 200
    assert rollback.json()["status"] == "PUBLISHED"
