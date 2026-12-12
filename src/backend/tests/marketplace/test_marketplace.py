import uuid
from typing import cast

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import crud
from app.agent.models import (
    AgentApproval,
    Connection,
    InteractionEvent,
    MatchCandidate,
    MatchRun,
    Offer,
    RequestVersion,
)
from app.agent.tools import ToolRegistry, ToolRisk
from app.models import UserCreate
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string


def new_user(client: TestClient, db: Session) -> tuple[uuid.UUID, dict[str, str]]:
    email = random_email()
    password = random_lower_string()
    user = crud.create_user(
        session=db, user_create=UserCreate(email=email, password=password)
    )
    return user.id, user_authentication_headers(
        client=client, email=email, password=password
    )


def create_offer(
    client: TestClient,
    headers: dict[str, str],
    *,
    title: str,
    visibility: str = "PUBLIC",
    circle_ids: list[str] | None = None,
    capacity: int = 2,
) -> dict[str, object]:
    response = client.post(
        "/api/v1/offers",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "title": title,
            "description": f"{title} Flutter 移动端原型开发",
            "tags": ["Flutter", "mobile"],
            "capacity": capacity,
            "visibility_scope": visibility,
            "circle_ids": circle_ids or [],
        },
    )
    assert response.status_code == 201, response.text
    offer = response.json()
    activated = client.post(
        f"/api/v1/offers/{offer['id']}:activate", headers=headers
    )
    assert activated.status_code == 200, activated.text
    return cast(dict[str, object], activated.json())


def create_open_request(client: TestClient, headers: dict[str, str]) -> dict[str, object]:
    response = client.post(
        "/api/v1/requests",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "raw_text": "寻找 Flutter 移动端开发伙伴做原型",
            "goal": "完成 Flutter 原型",
            "required_tags": ["Flutter"],
            "optional_tags": ["mobile"],
            "visibility_scope": "PRIVATE",
        },
    )
    assert response.status_code == 201, response.text
    request = response.json()
    activated = client.post(
        f"/api/v1/requests/{request['id']}:activate", headers=headers
    )
    assert activated.status_code == 200, activated.text
    return cast(dict[str, object], activated.json())


def run_match(
    client: TestClient, headers: dict[str, str], request_id: str
) -> tuple[dict[str, object], list[dict[str, object]]]:
    response = client.post(
        f"/api/v1/requests/{request_id}/match-runs",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert response.status_code == 202, response.text
    run = response.json()
    results = client.get(
        f"/api/v1/match-runs/{run['id']}/results", headers=headers
    )
    assert results.status_code == 200, results.text
    return run, results.json()["items"]


def test_saved_candidate_rechecks_invitation_after_pause_and_edit(
    client: TestClient, db: Session
) -> None:
    _, requester = new_user(client, db)
    _, recipient = new_user(client, db)
    offer = create_offer(client, recipient, title="暂停后不可邀请的 Flutter 候选")
    request = create_open_request(client, requester)
    run, items = run_match(client, requester, str(request["id"]))
    candidate = next(item for item in items if item["offer_id"] == offer["id"])
    candidate_id = candidate["candidate_id"]
    assert candidate["can_invite"] is True

    pause = client.post(f"/api/v1/requests/{request['id']}:pause", headers=requester)
    assert pause.status_code == 200
    results_url = f"/api/v1/match-runs/{run['id']}/results"
    saved = client.get(results_url, headers=requester)
    assert saved.status_code == 200
    assert next(item for item in saved.json()["items"] if item["candidate_id"] == candidate_id)["can_invite"] is False
    assert client.get(f"{results_url}/{candidate_id}", headers=requester).json()["can_invite"] is False
    assert client.get(f"/api/v1/match-candidates/{candidate_id}/chat", headers=requester).json()["can_invite"] is False
    invite = client.post("/api/v1/connections", headers={**requester, "Idempotency-Key": str(uuid.uuid4())}, json={
        "request_id": request["id"], "match_run_id": run["id"],
        "candidate_id": candidate_id, "initial_message": "一起做原型",
    })
    assert invite.status_code == 409
    assert invite.json()["code"] == "REQUEST_NOT_OPEN"

    active = client.post(f"/api/v1/requests/{request['id']}:activate", headers=requester)
    assert active.status_code == 200
    assert client.get(f"{results_url}/{candidate_id}", headers=requester).json()["can_invite"] is True
    changed = client.patch(f"/api/v1/requests/{request['id']}",
                           headers={**requester, "If-Match": str(active.json()["version"])},
                           json={"required_tags": ["another-required-skill"]})
    assert changed.status_code == 200
    assert client.get(f"{results_url}/{candidate_id}", headers=requester).json()["can_invite"] is False
    assert client.post(f"/api/v1/offers/{offer['id']}:pause", headers=recipient).status_code == 200


def test_manual_resources_are_idempotent_and_versioned(
    client: TestClient, db: Session
) -> None:
    _, headers = new_user(client, db)
    key = str(uuid.uuid4())
    payload = {
        "raw_text": "需要 Python 数据工程支持",
        "goal": "搭建数据管道",
        "required_tags": ["Python"],
        "optional_tags": ["ETL"],
        "visibility_scope": "PRIVATE",
    }
    created = client.post(
        "/api/v1/requests",
        headers={**headers, "Idempotency-Key": key},
        json=payload,
    )
    assert created.status_code == 201
    replay = client.post(
        "/api/v1/requests",
        headers={**headers, "Idempotency-Key": key},
        json=payload,
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == created.json()["id"]
    conflict = client.post(
        "/api/v1/requests",
        headers={**headers, "Idempotency-Key": key},
        json={**payload, "goal": "不同任务"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"

    request_id = created.json()["id"]
    stale = client.patch(
        f"/api/v1/requests/{request_id}",
        headers={**headers, "If-Match": '"99"'},
        json={"goal": "不会覆盖"},
    )
    assert stale.status_code == 412
    updated = client.patch(
        f"/api/v1/requests/{request_id}",
        headers={**headers, "If-Match": '"1"'},
        json={"goal": "搭建可演示的数据管道"},
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    second = client.post(
        "/api/v1/requests",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json={**payload, "goal": "第二个需求"},
    )
    assert second.status_code == 201
    first_page = client.get("/api/v1/requests?status=DRAFT&limit=1", headers=headers)
    assert first_page.status_code == 200
    assert first_page.headers["x-next-cursor"]
    next_page = client.get(
        f"/api/v1/requests?status=DRAFT&limit=1&cursor={first_page.headers['x-next-cursor']}",
        headers=headers,
    )
    assert next_page.status_code == 200
    assert next_page.json()[0]["id"] != first_page.json()[0]["id"]
    db.expire_all()
    versions = db.exec(
        select(RequestVersion).where(
            RequestVersion.request_id == uuid.UUID(request_id)
        )
    ).all()
    assert [item.version for item in versions] == [1, 2]

    validation = client.post(
        "/api/v1/offers",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
        json={"title": ""},
    )
    assert validation.status_code == 422
    assert validation.json()["code"] == "VALIDATION_ERROR"
    assert validation.json()["errors"][0]["field"] == "title"


def test_permission_filter_precedes_recall_and_match_run_is_reproducible(
    client: TestClient, db: Session
) -> None:
    requester_id, requester = new_user(client, db)
    _, public_owner = new_user(client, db)
    private_owner_id, private_owner = new_user(client, db)
    blocked_owner_id, blocked_owner = new_user(client, db)
    _, circle_owner = new_user(client, db)

    public = create_offer(client, public_owner, title="公开 Flutter 支持")
    create_offer(
        client,
        private_owner,
        title="不可见 Flutter 支持",
        visibility="PRIVATE",
    )
    create_offer(client, blocked_owner, title="被拉黑 Flutter 支持")

    circle_response = client.post(
        "/api/v1/circles",
        headers=circle_owner,
        json={"name": "Flutter 内测圈"},
    )
    assert circle_response.status_code == 201
    circle_id = circle_response.json()["id"]
    assert client.post(
        f"/api/v1/circles/{circle_id}/members",
        headers=circle_owner,
        json={"user_id": str(requester_id)},
    ).status_code == 204
    circle_offer = create_offer(
        client,
        circle_owner,
        title="圈内 Flutter 支持",
        visibility="SELECTED_CIRCLES",
        circle_ids=[circle_id],
    )

    assert client.post(
        "/api/v1/blocks",
        headers=requester,
        json={"user_id": str(blocked_owner_id)},
    ).status_code == 204
    request = create_open_request(client, requester)
    key = str(uuid.uuid4())
    first = client.post(
        f"/api/v1/requests/{request['id']}/match-runs",
        headers={**requester, "Idempotency-Key": key},
    )
    assert first.status_code == 202
    replay = client.post(
        f"/api/v1/requests/{request['id']}/match-runs",
        headers={**requester, "Idempotency-Key": key},
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]

    result = client.get(
        f"/api/v1/match-runs/{first.json()['id']}/results?limit=1",
        headers=requester,
    )
    assert result.status_code == 200
    page = result.json()
    assert page["has_more"] is True
    second_page = client.get(
        f"/api/v1/match-runs/{first.json()['id']}/results?limit=1&cursor={page['next_cursor']}",
        headers=requester,
    )
    items = page["items"] + second_page.json()["items"]
    assert {item["offer_id"] for item in items} == {public["id"], circle_offer["id"]}
    assert all("score" not in item and "features" not in item for item in items)
    assert all(item["reasons"] for item in items)

    db.expire_all()
    run = db.get(MatchRun, uuid.UUID(first.json()["id"]))
    assert run is not None
    assert run.config_snapshot["permission_filter_before_scoring"] is True
    assert run.request_snapshot["version"] == request["version"]
    candidates = db.exec(
        select(MatchCandidate).where(MatchCandidate.match_run_id == run.id)
    ).all()
    assert len(candidates) == 2
    assert all(candidate.features and candidate.evidence_snapshot for candidate in candidates)

    # Result rendering uses the immutable evidence snapshot, not the now-edited offer.
    public_db = db.get(Offer, uuid.UUID(str(public["id"])))
    assert public_db is not None
    public_db.title = "后来修改的标题"
    db.add(public_db)
    db.commit()
    frozen = client.get(
        f"/api/v1/match-runs/{run.id}/results", headers=requester
    ).json()["items"]
    assert "后来修改的标题" not in {item["title"] for item in frozen}
    assert private_owner_id not in {candidate.candidate_owner_id for candidate in candidates}


def test_connection_rechecks_permissions_and_records_idempotent_events(
    client: TestClient, db: Session
) -> None:
    _, requester = new_user(client, db)
    recipient_id, recipient = new_user(client, db)
    offer = create_offer(client, recipient, title="Flutter 邀请候选", capacity=1)
    request = create_open_request(client, requester)
    run, items = run_match(client, requester, str(request["id"]))
    candidate = next(item for item in items if item["offer_id"] == offer["id"])
    payload = {
        "request_id": request["id"],
        "match_run_id": run["id"],
        "candidate_id": candidate["candidate_id"],
        "initial_message": "想聊聊 Flutter 原型合作",
    }
    key = str(uuid.uuid4())
    created = client.post(
        "/api/v1/connections",
        headers={**requester, "Idempotency-Key": key},
        json=payload,
    )
    assert created.status_code == 201, created.text
    replay = client.post(
        "/api/v1/connections",
        headers={**requester, "Idempotency-Key": key},
        json=payload,
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == created.json()["id"]

    _, outsider = new_user(client, db)
    assert client.get(
        f"/api/v1/match-runs/{run['id']}", headers=outsider
    ).status_code == 404
    assert client.get(
        f"/api/v1/match-runs/{run['id']}/results/{candidate['candidate_id']}",
        headers=outsider,
    ).status_code == 404
    assert client.get(
        f"/api/v1/connections/{created.json()['id']}", headers=outsider
    ).status_code == 404

    connection_id = created.json()["id"]
    accept_key = str(uuid.uuid4())
    accepted = client.post(
        f"/api/v1/connections/{connection_id}:accept",
        headers={**recipient, "Idempotency-Key": accept_key},
    )
    assert accepted.status_code == 200
    assert accepted.json()["status"] == "ACCEPTED"
    replay_accept = client.post(
        f"/api/v1/connections/{connection_id}:accept",
        headers={**recipient, "Idempotency-Key": accept_key},
    )
    assert replay_accept.status_code == 200
    db.expire_all()
    events = db.exec(
        select(InteractionEvent).where(
            InteractionEvent.connection_id == uuid.UUID(connection_id)
        )
    ).all()
    assert {event.event_type for event in events} == {
        "INVITATION_SENT",
        "INVITATION_ACCEPTED",
    }
    assert db.exec(
        select(Connection).where(Connection.recipient_id == recipient_id)
    ).one().status == "ACCEPTED"

    full_request = create_open_request(client, requester)
    _, after_capacity = run_match(client, requester, str(full_request["id"]))
    assert offer["id"] not in {item["offer_id"] for item in after_capacity}

    # A saved candidate does not bypass current visibility changes.
    second_recipient_id, second_recipient = new_user(client, db)
    second_offer = create_offer(client, second_recipient, title="稍后暂停的候选")
    second_run, second_items = run_match(client, requester, str(request["id"]))
    second_candidate = next(
        item for item in second_items if item["offer_id"] == second_offer["id"]
    )
    assert client.post(
        "/api/v1/blocks",
        headers=requester,
        json={"user_id": str(second_recipient_id)},
    ).status_code == 204
    rejected = client.post(
        "/api/v1/connections",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "request_id": request["id"],
            "match_run_id": second_run["id"],
            "candidate_id": second_candidate["candidate_id"],
            "initial_message": "不应发送",
        },
    )
    assert rejected.status_code == 403
    assert rejected.json()["code"] == "USER_BLOCKED"

    _, third_recipient = new_user(client, db)
    third_offer = create_offer(client, third_recipient, title="稍后收紧可见性的候选")
    third_run, third_items = run_match(client, requester, str(request["id"]))
    third_candidate = next(
        item for item in third_items if item["offer_id"] == third_offer["id"]
    )
    hidden = client.patch(
        f"/api/v1/offers/{third_offer['id']}",
        headers={**third_recipient, "If-Match": f'"{third_offer["version"]}"'},
        json={"visibility_scope": "PRIVATE"},
    )
    assert hidden.status_code == 200
    visibility_rejected = client.post(
        "/api/v1/connections",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "request_id": request["id"],
            "match_run_id": third_run["id"],
            "candidate_id": third_candidate["candidate_id"],
            "initial_message": "也不应发送",
        },
    )
    assert visibility_rejected.status_code == 403
    assert visibility_rejected.json()["code"] == "OFFER_NOT_VISIBLE"


def test_agent_invitation_tool_requires_approval_and_replay_is_safe(
    client: TestClient, db: Session
) -> None:
    _, requester = new_user(client, db)
    _, recipient = new_user(client, db)
    offer = create_offer(client, recipient, title="Agent Flutter 候选")
    request = create_open_request(client, requester)
    run, items = run_match(client, requester, str(request["id"]))
    candidate = next(item for item in items if item["offer_id"] == offer["id"])

    registry = ToolRegistry()
    assert registry.get("send_invitation").risk_level == ToolRisk.R2_SIDE_EFFECT
    assert registry.get("explain_candidate").risk_level == ToolRisk.R0_READ_ONLY

    session_response = client.post(
        "/api/v1/agent/sessions", headers=requester, json={"title": "邀请候选"}
    )
    assert session_response.status_code == 201
    message_id = str(uuid.uuid4())
    agent_run = client.post(
        f"/api/v1/agent/sessions/{session_response.json()['id']}/runs",
        headers={**requester, "Idempotency-Key": message_id},
        json={
            "message": {"client_message_id": message_id, "content": "帮我邀请这个候选"},
            "client_context": {
                "active_request_id": request["id"],
                "active_match_run_id": run["id"],
                "active_candidate_id": candidate["candidate_id"],
            },
        },
    )
    assert agent_run.status_code == 202, agent_run.text
    run_state = client.get(
        f"/api/v1/agent/runs/{agent_run.json()['id']}", headers=requester
    )
    assert run_state.json()["status"] == "AWAITING_APPROVAL"
    db.expire_all()
    approval = db.exec(
        select(AgentApproval).where(
            AgentApproval.run_id == uuid.UUID(agent_run.json()["id"])
        )
    ).one()
    approved = client.post(
        f"/api/v1/agent/approvals/{approval.id}:approve",
        headers=requester,
        json={"version": approval.version, "reason": "确认发送"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "COMPLETED"
    replay = client.post(
        f"/api/v1/agent/approvals/{approval.id}:approve",
        headers=requester,
        json={"version": approval.version, "reason": "重复"},
    )
    assert replay.status_code == 409
    db.expire_all()
    connections = db.exec(
        select(Connection).where(
            Connection.candidate_id == uuid.UUID(str(candidate["candidate_id"]))
        )
    ).all()
    assert len(connections) == 1


def test_recipient_can_decline_and_event_is_append_only(
    client: TestClient, db: Session
) -> None:
    _, requester = new_user(client, db)
    _, recipient = new_user(client, db)
    offer = create_offer(client, recipient, title="可拒绝的 Flutter 候选")
    request = create_open_request(client, requester)
    run, items = run_match(client, requester, str(request["id"]))
    candidate = next(item for item in items if item["offer_id"] == offer["id"])
    invitation = client.post(
        "/api/v1/connections",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "request_id": request["id"],
            "match_run_id": run["id"],
            "candidate_id": candidate["candidate_id"],
            "initial_message": "邀请测试",
        },
    )
    assert invitation.status_code == 201
    declined = client.post(
        f"/api/v1/connections/{invitation.json()['id']}:decline",
        headers={**recipient, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert declined.status_code == 200
    assert declined.json()["status"] == "DECLINED"
    db.expire_all()
    event_types = {
        event.event_type
        for event in db.exec(
            select(InteractionEvent).where(
                InteractionEvent.connection_id == uuid.UUID(invitation.json()["id"])
            )
        ).all()
    }
    assert event_types == {"INVITATION_SENT", "INVITATION_DECLINED"}
