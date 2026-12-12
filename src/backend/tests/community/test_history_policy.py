import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from tests.community.test_communities import create_invite, redeem
from tests.content.test_message_attachments import upload
from tests.messaging.test_messaging import messaging_fixture


@pytest.mark.usefixtures("v6_features")
def test_new_member_history_is_filtered_across_read_paths(
    client: TestClient, db: Session, tmp_path: Path,
) -> None:
    previous_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        owner, member, newcomer, community_id, room_id = messaging_fixture(client, db)
        group_url = f"/api/v1/communities/{community_id}"
        updated = client.patch(group_url, headers={**owner, "If-Match": "1"},
                               json={"history_visible_to_new_members": False})
        assert updated.status_code == 200, updated.text
        assert updated.json()["history_visible_to_new_members"] is False
        old_payload = {"client_message_id": str(uuid.uuid4()), "content": "history-private"}
        old = client.post(f"/api/v1/rooms/{room_id}/messages", headers=owner, json=old_payload)
        assert old.status_code == 201, old.text
        old_id = old.json()["id"]
        media_id = upload(client, owner, b"secret file", filename="history-private.txt")
        assert client.post(f"/api/v1/messages/{old_id}/attachments",
                           headers={**owner, "If-Match": "1"},
                           json={"media_ids": [media_id]}).status_code == 200
        invite = create_invite(client, owner, community_id, max_uses=1)
        assert redeem(client, newcomer, invite["token"], key="history-new-member").status_code == 200
        messages = f"/api/v1/rooms/{room_id}/messages"
        files = f"/api/v1/communities/{community_id}/files"
        assert [item["id"] for item in client.get(messages, headers=owner).json()["items"]] == [old_id]
        assert client.get(messages, headers=newcomer).json()["items"] == []
        assert client.get(group_url, headers=newcomer).json()["my_unread_count"] == 0
        assert "history-private" not in client.get(
            f"/api/v1/rooms/{room_id}/events?follow=false", headers=newcomer).text
        assert "event: message.created" not in client.get(
            f"/api/v1/rooms/{room_id}/events?follow=false", headers=newcomer).text
        assert client.get(files, headers=newcomer).json()["items"] == []
        assert client.get(f"/api/v1/media/{media_id}", headers=newcomer).status_code == 404
        for category in ("MESSAGES", "FILES"):
            assert client.get("/api/v1/search", headers=newcomer,
                              params={"q": "history-private", "category": category}).json()["items"] == []
        assert client.post(messages, headers=newcomer, json={
            "client_message_id": str(uuid.uuid4()), "content": "reply",
            "reply_to_id": old_id,
        }).status_code == 404
        assert client.get(f"/api/v1/media/{media_id}", headers=owner).content == b"secret file"
        current = client.post(messages, headers=owner, json={
            "client_message_id": str(uuid.uuid4()), "content": "history-current",
        })
        assert current.status_code == 201, current.text
        assert [item["id"] for item in client.get(messages, headers=newcomer).json()["items"]] == [current.json()["id"]]
        assert client.get(group_url, headers=newcomer).json()["my_unread_count"] == 1
        assert "event: message.created" in client.get(
            f"/api/v1/rooms/{room_id}/events?follow=false", headers=newcomer).text
        assert len(client.get("/api/v1/search", headers=newcomer,
                              params={"q": "history-current", "category": "MESSAGES"}).json()["items"]) == 1
        assert client.patch(group_url, headers={**member, "If-Match": "2"},
                            json={"history_visible_to_new_members": True}).status_code == 404
        reopened = client.patch(group_url, headers={**owner, "If-Match": "2"},
                                json={"history_visible_to_new_members": True})
        assert reopened.status_code == 200, reopened.text
        assert any(item["id"] == old_id for item in client.get(messages, headers=newcomer).json()["items"])
        assert client.get(f"/api/v1/media/{media_id}", headers=newcomer).content == b"secret file"
        assert client.patch(group_url, headers={**owner, "If-Match": "3"},
                            json={"history_visible_to_new_members": False}).status_code == 200
        previous_payload = {"client_message_id": str(uuid.uuid4()), "content": "before-rejoin"}
        previous = client.post(messages, headers=member, json=previous_payload)
        assert previous.status_code == 201
        assert client.post(f"{group_url}/members/me:leave", headers=member).status_code == 200
        rejoin_invite = create_invite(client, owner, community_id, max_uses=1)
        assert redeem(client, member, rejoin_invite["token"], key="history-rejoin").status_code == 200
        assert previous.json()["id"] not in {item["id"] for item in client.get(messages, headers=member).json()["items"]}
        assert client.post(messages, headers=member, json=previous_payload).status_code == 404
        assert client.patch(f"/api/v1/messages/{previous.json()['id']}", headers=member,
                            json={"content": "edited", "expected_version": 1}).status_code == 404
        assert client.delete(f"/api/v1/messages/{previous.json()['id']}", headers=member).status_code == 404
    finally:
        settings.MEDIA_ROOT = previous_root
