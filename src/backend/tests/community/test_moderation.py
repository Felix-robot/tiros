import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.messaging.models import CommunityMessage, ModerationAction
from tests.messaging.test_messaging import messaging_fixture


def test_report_hide_mute_unmute_and_ban_are_deterministic(
    client: TestClient, db: Session
) -> None:
    owner_headers, member_headers, _, community_id, room_id = messaging_fixture(
        client, db
    )
    sent = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member_headers,
        json={"client_message_id": str(uuid.uuid4()), "content": "可疑广告"},
    )
    assert sent.status_code == 201
    message_id = sent.json()["id"]
    report = client.post(
        f"/api/v1/messages/{message_id}/reports",
        headers=owner_headers,
        json={"reason_code": "SPAM", "details": "重复广告"},
    )
    assert report.status_code == 201
    replay = client.post(
        f"/api/v1/messages/{message_id}/reports",
        headers=owner_headers,
        json={"reason_code": "SPAM", "details": "重复广告"},
    )
    assert replay.json()["id"] == report.json()["id"]

    hidden = client.post(
        f"/api/v1/communities/{community_id}/moderation-actions",
        headers=owner_headers,
        json={
            "action_type": "HIDE_MESSAGE",
            "message_id": message_id,
            "reason_code": "SPAM",
        },
    )
    assert hidden.status_code == 201, hidden.text
    history = client.get(f"/api/v1/rooms/{room_id}/messages", headers=member_headers)
    assert history.json()["items"][0]["content"] == ""
    persisted = db.get(CommunityMessage, uuid.UUID(message_id))
    assert persisted is not None
    assert persisted.content == "可疑广告"
    assert persisted.moderation_status == "HIDDEN"

    member_id = sent.json()["sender_id"]
    muted = client.post(
        f"/api/v1/communities/{community_id}/moderation-actions",
        headers=owner_headers,
        json={
            "action_type": "MUTE",
            "target_user_id": member_id,
            "reason_code": "SPAM",
        },
    )
    assert muted.status_code == 201
    blocked = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member_headers,
        json={"client_message_id": str(uuid.uuid4()), "content": "被禁言"},
    )
    assert blocked.status_code == 403
    unmuted = client.post(
        f"/api/v1/communities/{community_id}/moderation-actions",
        headers=owner_headers,
        json={
            "action_type": "UNMUTE",
            "target_user_id": member_id,
            "reason_code": "REVIEWED",
        },
    )
    assert unmuted.status_code == 201
    assert (
        client.post(
            f"/api/v1/rooms/{room_id}/messages",
            headers=member_headers,
            json={"client_message_id": str(uuid.uuid4()), "content": "解禁后"},
        ).status_code
        == 201
    )

    banned = client.post(
        f"/api/v1/communities/{community_id}/moderation-actions",
        headers=owner_headers,
        json={
            "action_type": "BAN",
            "target_user_id": member_id,
            "reason_code": "REPEATED_SPAM",
        },
    )
    assert banned.status_code == 201, banned.text
    assert (
        client.get(
            f"/api/v1/rooms/{room_id}/messages", headers=member_headers
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/rooms/{room_id}/events?follow=false",
            headers=member_headers,
        ).status_code
        == 404
    )
    assert db.get(ModerationAction, uuid.UUID(banned.json()["id"])) is not None
