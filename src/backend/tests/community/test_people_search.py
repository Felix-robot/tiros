import time
import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import (
    AgentApproval,
    AgentMessage,
    AgentRun,
    DemandRequest,
    MatchCandidate,
)
from app.core.config import settings
from tests.agent.test_agent_api import create_session
from tests.community.test_communities import (
    authenticated_user,
    create_community,
    current_code,
    join_code,
)


def create_active_capability(
    client: TestClient,
    headers: dict[str, str],
    community_id: str,
    *,
    title: str,
    key: str,
) -> str:
    created = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/capabilities",
        headers={**headers, "Idempotency-Key": key},
        json={
            "title": title,
            "description": "可以参与 AI Native 产品开发",
            "tags": ["react", "frontend"],
            "capacity": 3,
        },
    )
    assert created.status_code == 201, created.text
    offer_id = str(created.json()["id"])
    activated = client.post(
        f"{settings.API_V1_STR}/offers/{offer_id}:activate", headers=headers
    )
    assert activated.status_code == 200, activated.text
    return offer_id


def test_people_search_filters_other_communities_before_ranking(
    client: TestClient, db: Session
) -> None:
    _, requester_headers = authenticated_user(client, db)
    candidate, candidate_headers = authenticated_user(client, db)
    _, other_headers = authenticated_user(client, db)

    community = create_community(client, requester_headers)
    community_id = str(community["id"])
    invite = current_code(client, requester_headers, community_id)
    assert (
        join_code(
            client,
            candidate_headers,
            str(invite["token"]),
            key="join-search-candidate",
        ).status_code
        == 200
    )
    same_offer_id = create_active_capability(
        client,
        candidate_headers,
        community_id,
        title="React 前端工程师",
        key="same-community-capability",
    )

    other_community = create_community(client, other_headers)
    other_community_id = str(other_community["id"])
    other_offer_id = create_active_capability(
        client,
        other_headers,
        other_community_id,
        title="React 前端工程师",
        key="other-community-capability",
    )

    search = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/people-searches",
        headers={**requester_headers, "Idempotency-Key": "find-react-person"},
        json={
            "raw_text": "帮我找一位 React 前端工程师",
            "goal": "找 React 前端工程师",
            "required_tags": ["react"],
        },
    )
    assert search.status_code == 201, search.text
    assert search.json()["community_id"] == community_id
    assert search.json()["request_type"] == "PERSON"
    assert search.json()["execution_scope"] == "PRIVATE_SEARCH"
    assert search.json()["visibility_scope"] == "PRIVATE"
    assert search.json()["status"] == "OPEN"

    matched = client.post(
        f"{settings.API_V1_STR}/requests/{search.json()['id']}/match-runs",
        headers={**requester_headers, "Idempotency-Key": "match-react-person"},
    )
    assert matched.status_code == 202, matched.text
    results = client.get(
        f"{settings.API_V1_STR}/match-runs/{matched.json()['id']}/results",
        headers=requester_headers,
    )
    assert results.status_code == 200, results.text
    assert [item["offer_id"] for item in results.json()["items"]] == [
        same_offer_id
    ]
    assert other_offer_id not in {
        str(item.offer_id)
        for item in db.exec(select(MatchCandidate)).all()
    }
    assert candidate.id != uuid.UUID(other_offer_id)


def test_agent_people_search_in_validated_community_shows_results_at_once(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    db: Session,
) -> None:
    # 一键找人 (12-11): searching no longer creates a private draft first; the
    # results come back in the same run, with nothing drafted or approved.
    community = create_community(client, normal_user_token_headers)
    community_id = str(community["id"])
    session_id = create_session(client, normal_user_token_headers)
    message_id = str(uuid.uuid4())
    response = client.post(
        f"{settings.API_V1_STR}/agent/sessions/{session_id}/runs",
        headers={
            **normal_user_token_headers,
            "Idempotency-Key": message_id,
        },
        json={
            "message": {
                "client_message_id": message_id,
                "content": "帮我找一位懂 React 的前端工程师",
            },
            "client_context": {"active_community_id": community_id},
        },
    )
    assert response.status_code == 202, response.text
    run_id = uuid.UUID(response.json()["id"])
    run = None
    for _ in range(100):
        db.expire_all()
        run = db.get(AgentRun, run_id)
        if run and run.status == "COMPLETED":
            break
        time.sleep(0.05)
    assert run is not None
    assert run.status == "COMPLETED"
    assert run.checkpoint["intent_type"] == "PEOPLE_SEARCH"
    assert run.checkpoint["active_community_id"] == community_id
    reply = db.exec(
        select(AgentMessage).where(
            AgentMessage.run_id == run_id, AgentMessage.role == "assistant"
        )
    ).one()
    assert reply.content_json["type"] == "people_search"
    assert db.exec(
        select(DemandRequest).where(
            DemandRequest.owner_id == run.user_id,
            DemandRequest.community_id == uuid.UUID(community_id),
        )
    ).first() is None
    assert db.exec(
        select(AgentApproval).where(AgentApproval.run_id == run_id)
    ).first() is None


def test_agent_rejects_spoofed_community_context(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    db: Session,
) -> None:
    _, outsider_headers = authenticated_user(client, db)
    community = create_community(client, outsider_headers)
    session_id = create_session(client, normal_user_token_headers)
    response = client.post(
        f"{settings.API_V1_STR}/agent/sessions/{session_id}/runs",
        headers=normal_user_token_headers,
        json={
            "message": {
                "client_message_id": str(uuid.uuid4()),
                "content": "帮我找一位懂 React 的前端工程师",
            },
            "client_context": {"active_community_id": str(community["id"])},
        },
    )
    assert response.status_code == 202
    db.expire_all()
    run = db.get(AgentRun, uuid.UUID(response.json()["id"]))
    assert run is not None
    assert run.checkpoint["active_community_id"] != str(community["id"])
    assert db.exec(
        select(DemandRequest).where(
            DemandRequest.community_id == uuid.UUID(str(community["id"]))
        )
    ).first() is None
