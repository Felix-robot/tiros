import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from tests.community.test_communities import create_invite, redeem
from tests.messaging.test_messaging import messaging_fixture


@pytest.mark.usefixtures("v6_features")
def test_directory_filters_profiles_blocks_and_pages(client: TestClient, db: Session) -> None:
    owner, member, outsider, community_id, _ = messaging_fixture(client, db)
    url = f"/api/v1/communities/{community_id}/directory"
    assert client.get(url, headers=outsider).status_code == 404
    handle = "group" + uuid.uuid4().hex[:10]
    profile = client.put("/api/v1/profiles/me/public", headers=member, json={
        "handle": handle, "display_name": "公开姓名", "visibility": "PUBLIC",
    })
    assert profile.status_code == 200, profile.text
    page = client.get(url, headers=owner, params={"limit": 1})
    assert page.status_code == 200, page.text
    assert len(page.json()["items"]) == 1 and page.json()["next_cursor"]
    next_page = client.get(url, headers=owner, params={
        "limit": 1, "cursor": page.json()["next_cursor"],
    })
    assert next_page.status_code == 200 and len(next_page.json()["items"]) == 1
    assert next_page.json()["next_cursor"] is None
    items = page.json()["items"] + next_page.json()["items"]
    public = next(item for item in items if item["handle"] == handle)
    private = next(item for item in items if item["handle"] is None)
    assert public["display_name"] == "公开姓名"
    assert private["display_name"].startswith("成员 ")
    assert client.get(url, headers=owner, params={"cursor": str(uuid.uuid4())}).status_code == 404
    assert [item["user_id"] for item in client.get(url, headers=owner,
        params={"q": "公开姓名"}).json()["items"]] == [public["user_id"]]
    assert client.get(url, headers=owner, params={"q": "%"}).json()["items"] == []
    setting_url = f"/api/v1/communities/{community_id}/settings/me"
    changed = client.patch(setting_url, headers={**member, "If-Match": "0"},
                           json={"nickname": "群里昵称"})
    assert changed.status_code == 200, changed.text
    assert client.get(url, headers=owner, params={"q": "群里昵称"}).json()["items"][0]["display_name"] == "群里昵称"
    assert client.get(url, headers=owner, params={"q": "公开姓名"}).json()["items"][0]["display_name"] == "群里昵称"
    assert client.post("/api/v1/blocks", headers=owner,
                       json={"user_id": public["user_id"]}).status_code == 204
    assert all(item["user_id"] != public["user_id"] for item in client.get(url, headers=owner).json()["items"])
    assert all(item["user_id"] != private["user_id"] for item in client.get(url, headers=member).json()["items"])
    raw_members = client.get(f"/api/v1/communities/{community_id}/members", headers=member)
    assert raw_members.status_code == 200
    assert all(item["user_id"] != private["user_id"] for item in raw_members.json())
    invite = create_invite(client, owner, community_id)
    assert redeem(client, outsider, str(invite["token"]), key="directory-join").status_code == 200
    assert all(item["user_id"] != public["user_id"] for item in client.get(url, headers=owner).json()["items"])
    assert client.post(f"/api/v1/communities/{community_id}/members/me:leave", headers=outsider).status_code == 200
    assert client.get(url, headers=outsider).status_code == 404
    assert all(item["status"] == "ACTIVE" for item in client.get(
        f"/api/v1/communities/{community_id}/members", headers=member).json())
