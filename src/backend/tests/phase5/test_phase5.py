import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import (
    DemandRequest,
    InteractionEvent,
    MatchCandidate,
    OfflineEvaluationRun,
    RequestVersion,
    utc_now,
)
from app.marketplace.service import request_snapshot
from tests.marketplace.test_marketplace import (
    create_offer,
    create_open_request,
    new_user,
    run_match,
)


def test_frozen_judgment_set_and_offline_comparison_gate(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
) -> None:
    created = client.post(
        "/api/v1/analytics/judgment-sets",
        headers=superuser_token_headers,
        json={
            "version": f"pilot-{uuid.uuid4()}",
            "cases": [
                {
                    "query_id": "q1",
                    "request_type": "TALENT",
                    "circle": "PUBLIC",
                    "relevance": {"good": 3, "okay": 2, "bad": 0},
                },
                {
                    "query_id": "q2",
                    "request_type": "PROJECT",
                    "circle": "ALUMNI",
                    "relevance": {"exact": 3, "noise": 0},
                },
            ],
        },
    )
    assert created.status_code == 201, created.text
    payload = {
        "judgment_set_id": created.json()["id"],
        "algorithm_version": "hybrid-rrf-mmr-v3.0.0",
        "baseline_version": "lexical-v1",
        "config": {"rrf": 60, "mmr_lambda": 0.85},
        "baseline_rankings": {"q1": ["okay", "good"], "q2": ["noise", "exact"]},
        "candidate_rankings": {"q1": ["good", "okay"], "q2": ["exact", "noise"]},
    }
    evaluated = client.post(
        "/api/v1/analytics/offline-evaluations",
        headers=superuser_token_headers,
        json=payload,
    )
    assert evaluated.status_code == 201, evaluated.text
    assert evaluated.json()["passed"] is True
    assert "type:TALENT" in evaluated.json()["slice_metrics"]
    assert db.exec(select(OfflineEvaluationRun)).all()


def test_exposure_tracking_is_idempotent_private_and_results_are_diverse(
    client: TestClient, db: Session
) -> None:
    requester_id, requester = new_user(client, db)
    first_owner_id, first_owner = new_user(client, db)
    second_owner_id, second_owner = new_user(client, db)
    first = create_offer(client, first_owner, title="Flutter Alpha")
    create_offer(client, first_owner, title="Flutter Alpha duplicate")
    second = create_offer(client, second_owner, title="Flutter Beta")
    request = create_open_request(client, requester)
    run, items = run_match(client, requester, str(request["id"]))
    candidates = db.exec(
        select(MatchCandidate).where(
            MatchCandidate.match_run_id == uuid.UUID(str(run["id"]))
        )
    ).all()
    candidate_owners = {item.candidate_owner_id for item in candidates}
    assert len(candidate_owners) == len(candidates)
    assert {first_owner_id, second_owner_id}.issubset(candidate_owners)
    assert {str(item["offer_id"]) for item in items} & {
        str(first["id"]),
        str(second["id"]),
    }
    key = str(uuid.uuid4())
    body = {
        "items": [
            {"candidate_id": item["candidate_id"], "position": index}
            for index, item in enumerate(items, 1)
        ]
    }
    first_record = client.post(
        f"/api/v1/match-runs/{run['id']}/exposures",
        headers={**requester, "Idempotency-Key": key},
        json=body,
    )
    assert first_record.status_code == 200, first_record.text
    replay = client.post(
        f"/api/v1/match-runs/{run['id']}/exposures",
        headers={**requester, "Idempotency-Key": key},
        json=body,
    )
    assert replay.json()["recorded"] == 0
    cooled_candidate = items[0]
    for _ in range(2):
        assert (
            client.post(
                f"/api/v1/match-runs/{run['id']}/exposures",
                headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
                json={
                    "items": [
                        {
                            "candidate_id": cooled_candidate["candidate_id"],
                            "position": 1,
                        }
                    ]
                },
            ).status_code
            == 200
        )
    cooled_run, cooled_items = run_match(client, requester, str(request["id"]))
    assert cooled_run["id"] != run["id"]
    assert cooled_candidate["offer_id"] not in {
        item["offer_id"] for item in cooled_items
    }
    _, outsider = new_user(client, db)
    denied = client.post(
        f"/api/v1/match-runs/{run['id']}/exposures",
        headers={**outsider, "Idempotency-Key": str(uuid.uuid4())},
        json=body,
    )
    assert denied.status_code == 404
    exposures = db.exec(
        select(InteractionEvent).where(
            InteractionEvent.actor_id == requester_id,
            InteractionEvent.event_type == "RESULT_EXPOSED",
        )
    ).all()
    assert len(exposures) == len(items) + 2


def test_outcome_and_pilot_dashboards_answer_acceptance_questions(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
) -> None:
    _, requester = new_user(client, db)
    _, recipient = new_user(client, db)
    offer = create_offer(client, recipient, title="Flutter Outcome")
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
            "initial_message": "沟通结果回访测试",
        },
    )
    assert connection.status_code == 201, connection.text
    followup = client.post(
        f"/api/v1/agent/connections/{connection.json()['id']}/outcome-followup",
        headers=requester,
    )
    assert followup.status_code == 201
    completed = client.patch(
        f"/api/v1/agent/outcome-followups/{followup.json()['id']}",
        headers=requester,
        json={"outcome": "SUCCESS", "notes": "已开始真人交流"},
    )
    assert completed.status_code == 200
    assert db.exec(
        select(InteractionEvent).where(
            InteractionEvent.connection_id == uuid.UUID(connection.json()["id"]),
            InteractionEvent.event_type == "OUTCOME_REPORTED",
        )
    ).first()
    funnel = client.get(
        "/api/v1/analytics/dashboards/matching-funnel",
        headers=superuser_token_headers,
    )
    assert funnel.status_code == 200, funnel.text
    assert funnel.json()["requests_with_candidates"] >= 1
    assert funnel.json()["valid_connection_count"] >= 1
    assert "failure_reasons" in funnel.json()
    agent = client.get(
        "/api/v1/analytics/dashboards/agent", headers=superuser_token_headers
    )
    assert agent.status_code == 200
    assert {"run_count", "tool_usage", "total_tokens", "estimated_cost"} <= set(
        agent.json()
    )
    audits = client.get(
        "/api/v1/analytics/dashboards/agent/runs",
        headers=superuser_token_headers,
    )
    assert audits.status_code == 200
    if audits.json():
        assert {"completed_actions", "last_step", "estimated_cost"} <= set(
            audits.json()[0]
        )


def test_agent_vs_form_cohort_and_stable_assignment(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
) -> None:
    user_id, headers = new_user(client, db)
    first = client.post(
        "/api/v1/analytics/experiments/pilot-agent-vs-form/assignment",
        headers=headers,
    )
    second = client.post(
        "/api/v1/analytics/experiments/pilot-agent-vs-form/assignment",
        headers=headers,
    )
    assert first.status_code == 200
    assert first.json()["variant"] == second.json()["variant"]

    agent_request = DemandRequest(
        owner_id=user_id,
        status="OPEN",
        raw_text="Agent 创建的试点需求",
        goal="评估完成率",
        visibility_scope="PRIVATE",
        confirmed_at=utc_now(),
        structured_data={"request_type": "PILOT"},
    )
    db.add(agent_request)
    db.flush()
    db.add(
        RequestVersion(
            request_id=agent_request.id,
            owner_id=user_id,
            version=1,
            snapshot=request_snapshot(agent_request),
            change_type="AGENT_CREATED",
        )
    )
    db.commit()
    dashboard = client.get(
        "/api/v1/analytics/dashboards/experiments/pilot-agent-vs-form",
        headers=superuser_token_headers,
    )
    assert dashboard.status_code == 200, dashboard.text
    assert dashboard.json()["agent"]["request_count"] >= 1
    assert dashboard.json()["agent"]["publish_completion_rate"] > 0
    assert "valid_connection_rate" in dashboard.json()["agent"]
    assert "average_seconds_to_valid_connection" in dashboard.json()["form"]
