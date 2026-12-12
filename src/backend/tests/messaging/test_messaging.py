import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.messaging.models import CommunityMessage, CommunityRoomEvent
from tests.community.test_communities import (
    authenticated_user,
    create_community,
    current_code,
    join_code,
)


def messaging_fixture(
    client: TestClient, db: Session
) -> tuple[dict[str, str], dict[str, str], dict[str, str], str, str]:
    _, owner_headers = authenticated_user(client, db)
    _, member_headers = authenticated_user(client, db)
    _, outsider_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    community_id = str(community["id"])
    invite = current_code(client, owner_headers, community_id)
    assert (
        join_code(
            client, member_headers, str(invite["token"]), key="message-member"
        ).status_code
        == 200
    )
    room = client.post(
        f"/api/v1/communities/{community_id}/rooms",
        headers=owner_headers,
        json={"name": f"综合-{uuid.uuid4().hex[:8]}", "room_type": "GENERAL"},
    )
    assert room.status_code == 201, room.text
    return (
        owner_headers,
        member_headers,
        outsider_headers,
        community_id,
        str(room.json()["id"]),
    )


def test_message_sequence_idempotency_history_and_sse_reconnect(
    client: TestClient, db: Session
) -> None:
    _, member_headers, outsider_headers, _, room_id = messaging_fixture(client, db)
    first_id = str(uuid.uuid4())
    first_payload = {"client_message_id": first_id, "content": "大家好"}
    first = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member_headers,
        json=first_payload,
    )
    assert first.status_code == 201, first.text
    assert first.json()["seq"] == 1
    replay = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member_headers,
        json=first_payload,
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]
    conflict = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member_headers,
        json={"client_message_id": first_id, "content": "另一条消息"},
    )
    assert conflict.status_code == 409

    second = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member_headers,
        json={"client_message_id": str(uuid.uuid4()), "content": "第二条"},
    )
    assert second.status_code == 201
    assert second.json()["seq"] == 2
    assert (
        client.post(
            f"/api/v1/rooms/{room_id}/messages",
            headers=outsider_headers,
            json={"client_message_id": str(uuid.uuid4()), "content": "越权"},
        ).status_code
        == 404
    )

    history = client.get(f"/api/v1/rooms/{room_id}/messages", headers=member_headers)
    assert [item["seq"] for item in history.json()["items"]] == [1, 2]
    initial_events = client.get(
        f"/api/v1/rooms/{room_id}/events?follow=false", headers=member_headers
    )
    assert initial_events.status_code == 200
    assert initial_events.text.count("event: message.created") == 2

    edited = client.patch(
        f"/api/v1/messages/{second.json()['id']}",
        headers=member_headers,
        json={"content": "第二条（编辑）", "expected_version": 1},
    )
    assert edited.status_code == 200
    deleted = client.delete(
        f"/api/v1/messages/{first.json()['id']}", headers=member_headers
    )
    assert deleted.status_code == 200
    assert deleted.json()["content"] == ""
    reconnected = client.get(
        f"/api/v1/rooms/{room_id}/events?follow=false",
        headers={**member_headers, "Last-Event-ID": "2"},
    )
    assert "id: 1\n" not in reconnected.text
    assert "id: 2\n" not in reconnected.text
    assert "event: message.edited" in reconnected.text
    assert "event: message.deleted" in reconnected.text
    assert [event.seq for event in db.exec(select(CommunityRoomEvent)).all()][-4:] == [
        1,
        2,
        3,
        4,
    ]
    persisted = db.get(CommunityMessage, uuid.UUID(first.json()["id"]))
    assert persisted is not None
    assert persisted.deleted_at is not None


def test_announcement_room_restricts_member_posts(
    client: TestClient, db: Session
) -> None:
    owner_headers, member_headers, _, community_id, _ = messaging_fixture(client, db)
    room = client.post(
        f"/api/v1/communities/{community_id}/rooms",
        headers=owner_headers,
        json={"name": f"公告-{uuid.uuid4().hex[:8]}", "room_type": "ANNOUNCEMENT"},
    )
    assert room.status_code == 201
    room_id = room.json()["id"]
    denied = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member_headers,
        json={"client_message_id": str(uuid.uuid4()), "content": "成员公告"},
    )
    assert denied.status_code == 403
    allowed = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=owner_headers,
        json={"client_message_id": str(uuid.uuid4()), "content": "管理员公告"},
    )
    assert allowed.status_code == 201


def test_read_cursor_is_monotonic_and_bounded(client: TestClient, db: Session) -> None:
    owner_headers, member_headers, outsider_headers, community_id, room_id = messaging_fixture(client, db)
    cursor_url = f"/api/v1/rooms/{room_id}/read-cursor"
    assert client.get(cursor_url, headers=outsider_headers).status_code == 404
    assert client.get(cursor_url, headers=member_headers).json()["last_read_seq"] == 0
    incoming = client.post(f"/api/v1/rooms/{room_id}/messages", headers=owner_headers,
                           json={"client_message_id": str(uuid.uuid4()), "content": "未读"})
    assert incoming.status_code == 201
    assert client.get(f"/api/v1/communities/{community_id}", headers=member_headers).json()["my_unread_count"] == 1
    assert client.get(f"/api/v1/communities/{community_id}", headers=owner_headers).json()["my_unread_count"] == 0
    sent = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member_headers,
        json={"client_message_id": str(uuid.uuid4()), "content": "一条消息"},
    )
    assert sent.status_code == 201
    first = client.post(
        f"/api/v1/rooms/{room_id}/read-cursor",
        headers=member_headers,
        json={"last_read_seq": 2},
    )
    assert first.status_code == 200
    assert client.get(cursor_url, headers=member_headers).json()["last_read_seq"] == 2
    assert client.get(f"/api/v1/communities/{community_id}", headers=member_headers).json()["my_unread_count"] == 0
    lower = client.post(
        f"/api/v1/rooms/{room_id}/read-cursor",
        headers=member_headers,
        json={"last_read_seq": 0},
    )
    assert lower.json()["last_read_seq"] == 2
    too_high = client.post(
        f"/api/v1/rooms/{room_id}/read-cursor",
        headers=member_headers,
        json={"last_read_seq": 3},
    )
    assert too_high.status_code == 409
