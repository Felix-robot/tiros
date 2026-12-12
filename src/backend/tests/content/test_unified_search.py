import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.content.models import Channel
from app.core.config import settings
from tests.content.test_content_api import create_post
from tests.content.test_message_attachments import upload
from tests.messaging.test_messaging import messaging_fixture


def results(client: TestClient, headers: dict[str, str], q: str,
            category: str = "ALL", **params: object) -> list[dict[str, object]]:
    response = client.get("/api/v1/search", headers=headers,
                          params={"q": q, "category": category, **params})
    assert response.status_code == 200, response.text
    return response.json()["items"]  # type: ignore[no-any-return]


@pytest.mark.usefixtures("v6_features")
def test_search_filters_before_recall_and_paginates(client: TestClient, db: Session, tmp_path: Path) -> None:
    old_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        owner, member, outsider, _, room_id = messaging_fixture(client, db)
        marker = "find" + uuid.uuid4().hex[:10]
        owner_id = client.get("/api/v1/users/me", headers=owner).json()["id"]
        member_id = client.get("/api/v1/users/me", headers=member).json()["id"]
        public_profile = client.put("/api/v1/profiles/me/public", headers=member, json={
            "handle": marker, "display_name": marker, "visibility": "PUBLIC", "search_visible": True,
            "institution": "机构" + marker,
        })
        assert public_profile.status_code == 200
        institution_results = results(client, outsider, "机构" + marker, "PEOPLE")
        assert len(institution_results) == 1
        assert "自填机构" in str(institution_results[0]["excerpt"])
        public_post = create_post(client, member, body=f"public {marker}")
        private_post = create_post(client, member, body=f"contacts {marker}", visibility="CONTACTS")
        channel = Channel(slug=marker, name=marker)
        db.add(channel)
        db.commit()
        community = client.post("/api/v1/communities", headers=owner,
                                json={"name": marker, "slug": marker}).json()
        group_message = client.post(f"/api/v1/rooms/{room_id}/messages", headers=member,
                                    json={"client_message_id": str(uuid.uuid4()),
                                          "content": f"group {marker}"}).json()
        another_group_message = client.post(f"/api/v1/rooms/{room_id}/messages", headers=member,
                                    json={"client_message_id": str(uuid.uuid4()),
                                          "content": f"second group {marker}"}).json()
        media_id = upload(client, member, b"search me", filename=f"{marker}.txt")
        bound = client.post(f"/api/v1/messages/{group_message['id']}/attachments",
                            headers={**member, "If-Match": "1"}, json={"media_ids": [media_id]})
        assert bound.status_code == 200, bound.text
        relation = client.post("/api/v1/contacts/requests", headers=owner,
                               json={"handle": marker}).json()
        accepted = client.post(f"/api/v1/contacts/{relation['id']}:accept",
                               headers={**member, "If-Match": "1"}).json()
        conversation_id = accepted["conversation_id"]
        direct = client.post(f"/api/v1/conversations/{conversation_id}/messages",
                             headers=member, json={"client_message_id": str(uuid.uuid4()),
                                                   "content": f"private {marker}"}).json()
        direct_media_id = upload(client, member, b"private search", filename=f"{marker}-private.txt")
        assert client.post(f"/api/v1/messages/{direct['id']}/attachments",
                           headers={**member, "If-Match": "1"},
                           json={"media_ids": [direct_media_id]}).status_code == 200

        outsider_all = results(client, outsider, marker)
        assert {item["kind"] for item in outsider_all} == {"PEOPLE", "CHANNELS", "POSTS"}
        assert {item["id"] for item in outsider_all if item["kind"] == "POSTS"} == {public_post["id"]}
        owner_all = results(client, owner, marker)
        assert {item["kind"] for item in owner_all} == {
            "PEOPLE", "COMMUNITIES", "CHANNELS", "POSTS", "MESSAGES", "FILES",
        }
        assert private_post["id"] in {item["id"] for item in owner_all}
        assert direct["id"] in {item["id"] for item in owner_all}
        assert media_id in {item["id"] for item in owner_all}
        assert direct_media_id in {item["id"] for item in owner_all}
        assert community["id"] in {item["id"] for item in owner_all}
        first = client.get("/api/v1/search", headers=owner,
                           params={"q": marker, "category": "MESSAGES", "limit": 1}).json()
        assert len(first["items"]) == 1 and first["next_cursor"]
        second = client.get("/api/v1/search", headers=owner,
                            params={"q": marker, "category": "MESSAGES", "limit": 1,
                                    "cursor": first["next_cursor"]}).json()
        assert len(second["items"]) == 1 and second["items"][0]["id"] != first["items"][0]["id"]
        assert client.get("/api/v1/search", headers=owner,
                          params={"q": marker, "category": "MESSAGES", "cursor": "!"}).status_code == 422
        assert client.get("/api/v1/search", headers=owner,
                          params={"q": marker, "cursor": first["next_cursor"]}).status_code == 422
        file_page = client.get("/api/v1/search", headers=owner,
                               params={"q": marker, "category": "FILES", "limit": 1}).json()
        assert len(file_page["items"]) == 1 and file_page["next_cursor"]
        file_next = client.get("/api/v1/search", headers=owner,
                               params={"q": marker, "category": "FILES", "limit": 1,
                                       "cursor": file_page["next_cursor"]}).json()
        assert len(file_next["items"]) == 1 and file_next["items"][0]["id"] != file_page["items"][0]["id"]
        assert results(client, owner, marker + "%", "POSTS") == []
        assert results(client, outsider, marker, "FILES") == []
        assert results(client, outsider, marker, "MESSAGES") == []
        assert client.post("/api/v1/blocks", headers=owner,
                           json={"user_id": member_id}).status_code == 204
        assert results(client, owner, marker, "PEOPLE") == []
        assert results(client, owner, marker, "POSTS") == []
        assert results(client, owner, marker, "FILES") == []
        assert results(client, owner, marker, "MESSAGES") == []
        assert owner_id != member_id
        assert another_group_message["id"] != group_message["id"]
    finally:
        settings.MEDIA_ROOT = old_root
