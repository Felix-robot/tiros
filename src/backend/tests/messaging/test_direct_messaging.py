import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import OutboxEvent
from app.worker import handle_outbox_event
from tests.marketplace.test_marketplace import (
    create_offer,
    create_open_request,
    new_user,
    run_match,
)


def test_accepted_connection_creates_private_idempotent_conversation(
    client: TestClient, db: Session
) -> None:
    _, requester = new_user(client, db)
    _, recipient = new_user(client, db)
    _, outsider = new_user(client, db)
    offer = create_offer(client, recipient, title="Direct message candidate")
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
            "initial_message": "Let's talk",
        },
    )
    assert connection.status_code == 201
    assert client.get("/api/v1/conversations", headers=requester).json() == []
    accepted = client.post(
        f"/api/v1/connections/{connection.json()['id']}:accept",
        headers={**recipient, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert accepted.status_code == 200, accepted.text
    requester_conversations = client.get(
        "/api/v1/conversations", headers=requester
    ).json()
    recipient_conversations = client.get(
        "/api/v1/conversations", headers=recipient
    ).json()
    assert len(requester_conversations) == 1
    peer_fields = ("peer_id", "peer_name", "avatar_media_id")
    assert [{k: v for k, v in c.items() if k not in peer_fields} for c in requester_conversations] == [
        {k: v for k, v in c.items() if k not in peer_fields} for c in recipient_conversations
    ]
    conversation_id = requester_conversations[0]["id"]
    assert (
        client.get(
            f"/api/v1/conversations/{conversation_id}/messages",
            headers=outsider,
        ).status_code
        == 404
    )

    client_message_id = str(uuid.uuid4())
    payload = {"client_message_id": client_message_id, "content": "Hello"}
    sent = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        headers=requester,
        json=payload,
    )
    assert sent.status_code == 201
    assert sent.json()["seq"] == 1
    event = db.exec(select(OutboxEvent).where(
        OutboxEvent.aggregate_id == uuid.UUID(sent.json()["id"]),
        OutboxEvent.event_type == "direct_message.created",
    )).one()
    handle_outbox_event(db, event)
    db.commit()
    notice = next(item for item in client.get("/api/v1/notifications/me", headers=recipient).json()
                  if item["event_type"] == "direct_message.created")
    assert notice["target_kind"] == "connection_chat"
    assert notice["target_id"] == connection.json()["id"]
    assert client.get("/api/v1/notifications/me", headers=outsider).json() == []
    cursor_url = f"/api/v1/conversations/{conversation_id}/read-cursor"
    assert client.get(cursor_url, headers=outsider).status_code == 404
    assert client.post(cursor_url, headers=outsider, json={"last_read_seq": 1}).status_code == 404
    assert client.get(cursor_url, headers=recipient).json()["last_read_seq"] == 0
    assert client.get("/api/v1/conversations", headers=recipient).json()[0]["unread_count"] == 1
    assert client.get("/api/v1/conversations", headers=requester).json()[0]["unread_count"] == 0
    replay = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        headers=requester,
        json=payload,
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == sent.json()["id"]
    reply = client.post(
        f"/api/v1/conversations/{conversation_id}/messages",
        headers=recipient,
        json={"client_message_id": str(uuid.uuid4()), "content": "Hi"},
    )
    assert reply.status_code == 201
    assert reply.json()["seq"] == 2
    assert client.get("/api/v1/conversations", headers=requester).json()[0]["unread_count"] == 1
    assert client.post(cursor_url, headers=requester, json={"last_read_seq": 3}).status_code == 409
    assert client.post(cursor_url, headers=requester, json={"last_read_seq": 2}).json()["last_read_seq"] == 2
    assert client.post(cursor_url, headers=requester, json={"last_read_seq": 1}).json()["last_read_seq"] == 2
    assert client.get("/api/v1/conversations", headers=requester).json()[0]["unread_count"] == 0
    assert client.get("/api/v1/conversations", headers=recipient).json()[0]["unread_count"] == 1
    assert client.post(cursor_url, headers=recipient, json={"last_read_seq": 1}).json()["last_read_seq"] == 1
    assert client.get("/api/v1/conversations", headers=recipient).json()[0]["unread_count"] == 0
    messages = client.get(
        f"/api/v1/conversations/{conversation_id}/messages",
        headers=requester,
    )
    assert [item["content"] for item in messages.json()] == ["Hello", "Hi"]
