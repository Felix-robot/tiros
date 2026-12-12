"""V6 features that conflict with the Tiros MVP product design are switched
off by default (产品文档包 4.3、第二轮确认表、C-5); the switched-off code
stays tested with the ``v6_features`` fixture elsewhere. Contact requests were
switched on again on 12-11 (CTO: new users must be able to add friends)."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import AgentPreference
from app.core.config import settings
from app.models import OutboxEvent
from app.notifications.models import UserNotification
from app.persona.insights import insights_due, maybe_generate_insights
from tests.community.test_communities import authenticated_user, create_community
from tests.tiros.test_invite_codes import code_of, join, problem

API = settings.API_V1_STR


def test_join_approval_is_off_by_default(client: TestClient, db: Session) -> None:
    _, owner = authenticated_user(client, db)
    created = client.post(
        f"{API}/communities",
        headers=owner,
        json={"name": "Review group", "join_policy": "REQUEST_APPROVAL"},
    )
    assert created.status_code == 422
    assert created.json()["code"] == "JOIN_APPROVAL_DISABLED"

    project = client.post(
        f"{API}/communities", headers=owner, json={"name": "P", "kind": "PROJECT"}
    ).json()
    url = f"{API}/communities/{project['id']}"
    changed = client.patch(
        url,
        headers={**owner, "If-Match": str(project["version"])},
        json={"join_policy": "REQUEST_APPROVAL"},
    )
    assert changed.status_code == 422


@pytest.mark.usefixtures("v6_features")
def test_code_cannot_bypass_join_approval(client: TestClient, db: Session) -> None:
    _, owner = authenticated_user(client, db)
    _, joiner = authenticated_user(client, db)
    community = client.post(
        f"{API}/communities",
        headers=owner,
        json={"name": "Review group", "join_policy": "REQUEST_APPROVAL"},
    ).json()
    code = code_of(client, owner, community["id"])["code"]
    response = join(client, joiner, code)
    assert response.status_code == 409
    assert problem(response)[0] == "JOIN_APPROVAL_REQUIRED"


def test_every_member_can_share_the_code(client: TestClient, db: Session) -> None:
    _, owner = authenticated_user(client, db)
    _, member = authenticated_user(client, db)
    project = client.post(
        f"{API}/communities", headers=owner, json={"name": "P", "kind": "PROJECT"}
    ).json()
    code = code_of(client, owner, project["id"])["code"]
    assert join(client, member, code).status_code == 200
    detail = client.get(f"{API}/communities/{project['id']}", headers=member)
    assert detail.json()["my_can_invite"] is True
    assert code_of(client, member, project["id"])["code"] == code


def test_group_files_are_closed(client: TestClient, db: Session) -> None:
    _, owner = authenticated_user(client, db)
    community = create_community(client, owner)
    files = client.get(f"{API}/communities/{community['id']}/files", headers=owner)
    assert files.status_code == 404
    assert files.json()["code"] == "FEATURE_NOT_AVAILABLE"


def test_new_users_find_each_other_add_contact_and_message(
    client: TestClient, db: Session
) -> None:
    """12-11 (CTO): adding friends is open by default. Two fresh accounts with no
    public page: each sets one up the way 编辑资料 does (PUBLIC, searchable),
    A finds B by name, asks, B accepts, and they can message each other."""
    assert settings.CONTACT_REQUESTS_ENABLED is True
    _, a = authenticated_user(client, db)
    b_user, b = authenticated_user(client, db)
    empty = client.get(f"{API}/profiles/me/public", headers=b)
    assert empty.status_code == 200 and empty.json() is None
    tag = uuid.uuid4().hex[:8]
    for headers, handle, name in ((a, f"a{tag}", f"甲{tag}"), (b, f"b{tag}", f"乙{tag}")):
        made = client.put(f"{API}/profiles/me/public", headers=headers, json={
            "handle": handle, "display_name": name, "headline": "在找队友",
            "bio": "", "institution": "", "visibility": "PUBLIC",
            "search_visible": True, "recommend_visible": True,
            "reply_history_visible": False,
        })
        assert made.status_code == 200, made.text
    found = client.get(f"{API}/search/people", headers=a, params={"q": f"乙{tag}"}).json()
    assert [p["handle"] for p in found] == [f"b{tag}"]
    sent = client.post(f"{API}/contacts/requests", headers=a, json={"handle": f"b{tag}"})
    assert sent.status_code == 201, sent.text
    incoming = client.get(f"{API}/contacts", headers=b).json()
    assert len(incoming) == 1 and incoming[0]["status"] == "PENDING"
    assert incoming[0]["recipient_id"] == str(b_user.id)
    accepted = client.post(
        f"{API}/contacts/{incoming[0]['id']}:accept",
        headers={**b, "If-Match": str(incoming[0]["version"])},
    )
    assert accepted.status_code == 200, accepted.text
    conv = client.get(f"{API}/contacts", headers=a).json()[0]["conversation_id"]
    assert conv
    url = f"{API}/conversations/{conv}/messages"
    sent_msg = client.post(url, headers=a, json={"content": "你好", "client_message_id": str(uuid.uuid4())})
    assert sent_msg.status_code == 201, sent_msg.text
    reply = client.post(url, headers=b, json={"content": "你好呀", "client_message_id": str(uuid.uuid4())})
    assert reply.status_code == 201, reply.text
    assert [m["content"] for m in client.get(url, headers=a).json()] == ["你好", "你好呀"]


def test_insights_respect_use_memory(client: TestClient, db: Session) -> None:
    user, _ = authenticated_user(client, db)
    db.add(AgentPreference(owner_id=user.id, use_memory=False))
    db.commit()
    assert insights_due(db, user.id) is False
    assert maybe_generate_insights(db, user_id=user.id, force=True) == []


def test_pending_insights_reach_notification_center(
    client: TestClient, db: Session
) -> None:
    from app.worker import handle_outbox_event

    user, headers = authenticated_user(client, db)
    event = OutboxEvent(
        aggregate_type="profile_insight",
        aggregate_id=user.id,
        event_type="profile.insights.generated",
        payload={"owner_id": str(user.id), "count": 2},
    )
    db.add(event)
    db.commit()
    for _ in range(2):  # idempotent on redelivery
        handle_outbox_event(db, event)
        db.commit()
    rows = db.exec(
        select(UserNotification).where(UserNotification.user_id == user.id)
    ).all()
    assert [row.event_type for row in rows] == ["profile.insights.generated"]
    listed = client.get(f"{API}/notifications/me", headers=headers).json()
    assert any(item["event_type"] == "profile.insights.generated" for item in listed)
    assert uuid.UUID(listed[0]["resource_id"]) == user.id


@pytest.mark.usefixtures("v6_features")
def test_existing_approval_group_can_still_save_settings(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, owner = authenticated_user(client, db)
    group = client.post(
        f"{API}/communities",
        headers=owner,
        json={"name": "Old review group", "join_policy": "REQUEST_APPROVAL"},
    ).json()
    monkeypatch.setattr(settings, "COMMUNITY_JOIN_APPROVAL_ENABLED", False)
    saved = client.patch(
        f"{API}/communities/{group['id']}",
        headers={**owner, "If-Match": str(group["version"])},
        json={"name": "Renamed", "join_policy": "REQUEST_APPROVAL"},
    )
    assert saved.status_code == 200, saved.text
