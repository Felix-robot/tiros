import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from tests.messaging.test_messaging import messaging_fixture


@pytest.mark.usefixtures("v6_features")
def test_member_settings_are_private_and_versioned(client: TestClient, db: Session) -> None:
    owner, member, outsider, community_id, _ = messaging_fixture(client, db)
    url = f"/api/v1/communities/{community_id}/settings/me"
    assert client.get(url, headers=outsider).status_code == 404
    initial = client.get(url, headers=member)
    assert initial.status_code == 200
    assert initial.json()["version"] == 0
    assert initial.json()["alias"] == ""
    assert client.patch(url, headers=member, json={"alias": "私人备注"}).status_code == 428
    assert client.patch(url, headers={**member, "If-Match": "1"},
                        json={"alias": "私人备注"}).status_code == 412
    changed = client.patch(url, headers={**member, "If-Match": "0"}, json={
        "alias": " 私人备注 ", "nickname": "我的昵称", "pinned": True, "mute_mode": "IMPORTANT",
    })
    assert changed.status_code == 200, changed.text
    assert changed.json()["alias"] == "私人备注"
    assert changed.json()["version"] == 1
    assert client.get(url, headers=owner).json()["alias"] == ""
    member_community = client.get(f"/api/v1/communities/{community_id}", headers=member).json()
    owner_community = client.get(f"/api/v1/communities/{community_id}", headers=owner).json()
    assert member_community["my_alias"] == "私人备注"
    assert member_community["my_pinned"] is True
    assert owner_community["my_alias"] == ""
    assert client.patch(url, headers={**outsider, "If-Match": "0"},
                        json={"alias": "越权"}).status_code == 404
    assert client.patch(url, headers={**member, "If-Match": "0"},
                        json={"hidden": True}).status_code == 412
    assert client.patch(url, headers={**member, "If-Match": "1"},
                        json={"mute_mode": "INVALID"}).status_code == 422
    second = client.patch(url, headers={**member, "If-Match": "1"}, json={"hidden": True})
    assert second.status_code == 200 and second.json()["version"] == 2
    assert second.json()["hidden"] is True
    assert client.patch(url, headers={**member, "If-Match": "2"}, json={}).status_code == 400
    assert client.get(url, headers=member).json()["alias"] == "私人备注"
    group_url = f"/api/v1/communities/{community_id}"
    assert client.patch(group_url, headers={**member, "If-Match": "1"},
                        json={"join_policy": "REQUEST_APPROVAL"}).status_code == 404
    owner_update = client.patch(group_url, headers={**owner, "If-Match": "1"},
                                json={"join_policy": "REQUEST_APPROVAL"})
    assert owner_update.status_code == 200 and owner_update.json()["join_policy"] == "REQUEST_APPROVAL"
