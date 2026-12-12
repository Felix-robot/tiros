import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.agent.models import OutboxEvent
from app.notifications.models import UserNotification
from app.worker import handle_outbox_event
from tests.community.test_communities import authenticated_user


@pytest.mark.usefixtures("v6_features")
def test_contact_consent_direct_messages_and_block(client: TestClient, db: Session) -> None:
    requester, requester_headers = authenticated_user(client, db)
    recipient, recipient_headers = authenticated_user(client, db)
    _, outsider_headers = authenticated_user(client, db)
    handle = "contact" + uuid.uuid4().hex[:12]
    profile = client.put("/api/v1/profiles/me/public", headers=recipient_headers, json={
        "handle": handle, "display_name": "Recipient", "visibility": "PUBLIC",
    })
    assert profile.status_code == 200, profile.text
    sent = client.post("/api/v1/contacts/requests", headers=requester_headers, json={"handle": handle})
    assert sent.status_code == 201, sent.text
    relation = sent.json()
    assert relation["status"] == "PENDING"
    assert relation["conversation_id"] is None
    assert client.post("/api/v1/contacts/requests", headers=requester_headers,
                       json={"handle": handle}).json()["id"] == relation["id"]
    assert client.get("/api/v1/conversations", headers=requester_headers).json() == []
    assert client.get("/api/v1/contacts", headers=outsider_headers).json() == []
    incoming = client.get("/api/v1/contacts", headers=recipient_headers).json()
    assert len(incoming) == 1 and incoming[0]["requester_id"] == str(requester.id)
    accept_url = f"/api/v1/contacts/{relation['id']}:accept"
    assert client.post(accept_url, headers=recipient_headers).status_code == 428
    assert client.post(accept_url, headers={**outsider_headers, "If-Match": "1"}).status_code == 404
    accepted = client.post(accept_url, headers={**recipient_headers, "If-Match": "1"})
    assert accepted.status_code == 200, accepted.text
    conversation_id = accepted.json()["conversation_id"]
    assert conversation_id
    assert client.post(accept_url, headers={**recipient_headers, "If-Match": "1"}).status_code == 412
    assert len(client.get("/api/v1/conversations", headers=requester_headers).json()) == 1
    message_url = f"/api/v1/conversations/{conversation_id}/messages"
    assert client.get(message_url, headers=outsider_headers).status_code == 404
    payload = {"content": "Hello", "client_message_id": str(uuid.uuid4())}
    first = client.post(message_url, headers=requester_headers, json=payload)
    assert first.status_code == 201, first.text
    replay = client.post(message_url, headers=requester_headers, json=payload)
    assert replay.status_code == 200 and replay.json()["id"] == first.json()["id"]
    assert [item["content"] for item in client.get(message_url, headers=recipient_headers).json()] == ["Hello"]
    message_event = db.exec(select(OutboxEvent).where(
        OutboxEvent.aggregate_id == uuid.UUID(first.json()["id"]),
        OutboxEvent.event_type == "direct_message.created",
    )).one()
    handle_outbox_event(db, message_event)
    db.commit()
    recipient_notices = client.get("/api/v1/notifications/me", headers=recipient_headers).json()
    direct_notice = next(item for item in recipient_notices if item["event_type"] == "direct_message.created")
    assert direct_notice["target_kind"] == "contact_chat"
    assert direct_notice["target_id"] == relation["id"]
    assert client.get("/api/v1/notifications/me", headers=outsider_headers).json() == []
    events = db.exec(select(OutboxEvent).where(
        col(OutboxEvent.aggregate_id) == uuid.UUID(relation["id"]),
    )).all()
    assert {event.event_type for event in events} == {"contact.requested", "contact.accepted"}
    for event in events:
        handle_outbox_event(db, event)
        handle_outbox_event(db, event)
    db.commit()
    notifications = db.exec(select(UserNotification).where(
        col(UserNotification.event_id).in_([event.id for event in events]),
    )).all()
    assert len(notifications) == 2
    blocked = client.post("/api/v1/blocks", headers=recipient_headers,
                          json={"user_id": str(requester.id)})
    assert blocked.status_code == 204
    assert client.get(message_url, headers=requester_headers).status_code == 404
    assert client.post(message_url, headers=recipient_headers,
                       json={"content": "Blocked", "client_message_id": str(uuid.uuid4())}).status_code == 404
    assert client.get("/api/v1/conversations", headers=requester_headers).json() == []
    assert client.get("/api/v1/contacts", headers=recipient_headers).json() == []
    assert recipient.id != requester.id


@pytest.mark.usefixtures("v6_features")
def test_contact_decline_and_remove(client: TestClient, db: Session) -> None:
    _, requester_headers = authenticated_user(client, db)
    _, recipient_headers = authenticated_user(client, db)
    handle = "contact" + uuid.uuid4().hex[:12]
    assert client.put("/api/v1/profiles/me/public", headers=recipient_headers, json={
        "handle": handle, "display_name": "Recipient", "visibility": "PUBLIC",
    }).status_code == 200
    relation = client.post("/api/v1/contacts/requests", headers=requester_headers,
                           json={"handle": handle}).json()
    declined = client.post(f"/api/v1/contacts/{relation['id']}:decline",
                           headers={**recipient_headers, "If-Match": "1"})
    assert declined.status_code == 200
    assert declined.json()["status"] == "DECLINED"
    assert client.get("/api/v1/contacts", headers=requester_headers).json() == []
    assert client.post("/api/v1/contacts/requests", headers=requester_headers,
                       json={"handle": handle}).status_code == 409


@pytest.mark.usefixtures("v6_features")
def test_removed_contact_cannot_read_old_messages(client: TestClient, db: Session) -> None:
    _, requester_headers = authenticated_user(client, db)
    _, recipient_headers = authenticated_user(client, db)
    handle = "contact" + uuid.uuid4().hex[:12]
    assert client.put("/api/v1/profiles/me/public", headers=recipient_headers, json={
        "handle": handle, "display_name": "Recipient", "visibility": "PUBLIC",
    }).status_code == 200
    relation = client.post("/api/v1/contacts/requests", headers=requester_headers,
                           json={"handle": handle}).json()
    accepted = client.post(f"/api/v1/contacts/{relation['id']}:accept",
                           headers={**recipient_headers, "If-Match": "1"}).json()
    url = f"/api/v1/conversations/{accepted['conversation_id']}/messages"
    assert client.post(url, headers=requester_headers, json={
        "content": "Before removal", "client_message_id": str(uuid.uuid4()),
    }).status_code == 201
    assert client.delete(f"/api/v1/contacts/{relation['id']}",
                         headers={**requester_headers, "If-Match": "1"}).status_code == 412
    removed = client.delete(f"/api/v1/contacts/{relation['id']}",
                            headers={**requester_headers, "If-Match": "2"})
    assert removed.status_code == 200 and removed.json()["status"] == "REMOVED"
    assert client.get(url, headers=requester_headers).status_code == 404
    assert client.get(url, headers=recipient_headers).status_code == 404
    assert client.get("/api/v1/conversations", headers=requester_headers).json() == []
    assert client.get("/api/v1/contacts", headers=recipient_headers).json() == []
