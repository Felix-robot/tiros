import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.agent.models import OutboxEvent
from app.notifications.models import UserNotification
from tests.community.test_communities import authenticated_user


def test_notification_owner_read_and_preference_isolation(client: TestClient, db: Session) -> None:
    recipient, recipient_headers = authenticated_user(client, db)
    _, stranger_headers = authenticated_user(client, db)
    event = OutboxEvent(aggregate_type="contact_relation", aggregate_id=uuid.uuid4(),
                        event_type="contact.requested", payload={})
    db.add(event)
    db.flush()
    notice = UserNotification(event_id=event.id, user_id=recipient.id,
                              event_type="contact.requested", resource_id=event.aggregate_id)
    db.add(notice)
    db.commit()
    mine = client.get("/api/v1/notifications/me", headers=recipient_headers)
    assert mine.status_code == 200
    assert notice.id.hex in {uuid.UUID(row["id"]).hex for row in mine.json()}
    assert notice.id.hex not in {uuid.UUID(row["id"]).hex for row in client.get(
        "/api/v1/notifications/me", headers=stranger_headers).json()}
    read_url = f"/api/v1/notifications/me/{notice.id}:read"
    assert client.post(read_url, headers=stranger_headers).status_code == 404
    first = client.post(read_url, headers=recipient_headers)
    assert first.status_code == 200 and first.json()["read_at"]
    assert client.post(read_url, headers=recipient_headers).json()["read_at"] == first.json()["read_at"]
    preference_url = "/api/v1/notifications/preferences/contact.requested"
    assert client.put(preference_url, headers=recipient_headers, json={"enabled": False}).status_code == 200
    assert client.get("/api/v1/notifications/preferences", headers=recipient_headers).json()[0]["enabled"] is False
    assert client.get("/api/v1/notifications/preferences", headers=stranger_headers).json() == []
    assert client.put("/api/v1/notifications/preferences/unknown.event", headers=recipient_headers,
                      json={"enabled": False}).status_code == 422
