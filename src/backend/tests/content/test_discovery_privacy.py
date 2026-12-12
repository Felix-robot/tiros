import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.community.models import Community, CommunityMembership
from tests.marketplace.test_marketplace import (
    new_user,
    run_match,
)

PRIVACY_TAG = "privacy-v6-isolated"


def privacy_offer(client: TestClient, headers: dict[str, str], title: str) -> dict[str, object]:
    response = client.post("/api/v1/offers", headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
                           json={"title": title, "description": title, "tags": [PRIVACY_TAG],
                                 "capacity": 10, "visibility_scope": "PUBLIC"})
    assert response.status_code == 201, response.text
    activated = client.post(f"/api/v1/offers/{response.json()['id']}:activate", headers=headers)
    assert activated.status_code == 200, activated.text
    return activated.json()  # type: ignore[no-any-return]


def privacy_request(client: TestClient, headers: dict[str, str]) -> dict[str, object]:
    response = client.post("/api/v1/requests", headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
                           json={"raw_text": "寻找隐私测试伙伴", "goal": "测试隐私权限",
                                 "required_tags": [PRIVACY_TAG], "visibility_scope": "PRIVATE"})
    assert response.status_code == 201, response.text
    activated = client.post(f"/api/v1/requests/{response.json()['id']}:activate", headers=headers)
    assert activated.status_code == 200, activated.text
    return activated.json()  # type: ignore[no-any-return]


def set_privacy(client: TestClient, headers: dict[str, str], *, version: int,
                recommendable: bool, scope: str) -> dict[str, object]:
    response = client.put("/api/v1/privacy/me", headers={**headers, "If-Match": str(version)},
                          json={"tiros_recommendable": recommendable, "invitation_scope": scope})
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_privacy_version_and_match_filter_before_ranking(client: TestClient, db: Session) -> None:
    requester_id, requester = new_user(client, db)
    owner_id, owner = new_user(client, db)
    _, outsider = new_user(client, db)
    own = client.get("/api/v1/privacy/me", headers=owner)
    assert own.status_code == 200
    assert own.json() == {"tiros_recommendable": True, "invitation_scope": "ANYONE",
                          "follows_visibility": "ALL", "read_receipts": True, "guide_done": False, "version": 1}
    assert own.headers["etag"] == '"1"'
    assert client.put("/api/v1/privacy/me", headers=owner, json={
        "tiros_recommendable": False, "invitation_scope": "NONE",
    }).status_code == 428
    privacy_offer(client, owner, title="Privacy matching")
    request = privacy_request(client, requester)
    run, candidates = run_match(client, requester, str(request["id"]))
    assert len(candidates) == 1
    candidate_id = candidates[0]["candidate_id"]

    assert set_privacy(client, owner, version=1, recommendable=False,
                       scope="ANYONE")["version"] == 2
    assert run_match(client, requester, str(request["id"]))[1] == []
    assert client.get(f"/api/v1/match-runs/{run['id']}/results", headers=requester).json()["items"] == []
    assert client.get(f"/api/v1/match-runs/{run['id']}/results/{candidate_id}",
                      headers=requester).status_code == 404
    assert client.get(f"/api/v1/match-candidates/{candidate_id}/chat",
                      headers=requester).status_code == 404
    hidden_exposure = client.post(f"/api/v1/match-runs/{run['id']}/exposures",
                                  headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
                                  json={"items": [{"candidate_id": candidate_id, "position": 1}]})
    assert hidden_exposure.status_code == 404
    assert client.get("/api/v1/privacy/me", headers=outsider).json()["version"] == 1
    assert client.put("/api/v1/privacy/me", headers={**owner, "If-Match": "1"}, json={
        "tiros_recommendable": True, "invitation_scope": "ANYONE",
    }).status_code == 412

    set_privacy(client, owner, version=2, recommendable=True, scope="NONE")
    assert run_match(client, requester, str(request["id"]))[1] == []
    stale_invite = client.post("/api/v1/connections", headers={**requester,
                               "Idempotency-Key": str(uuid.uuid4())}, json={
        "request_id": request["id"], "match_run_id": run["id"],
        "candidate_id": candidate_id, "initial_message": "一起做 Flutter 项目",
    })
    assert stale_invite.status_code == 403
    assert stale_invite.json()["code"] == "INVITATION_NOT_ALLOWED"

    set_privacy(client, owner, version=3, recommendable=True, scope="SHARED_COMMUNITIES")
    assert run_match(client, requester, str(request["id"]))[1] == []
    community = Community(name="Privacy shared", slug="privacy-" + uuid.uuid4().hex[:10], owner_id=requester_id)
    db.add(community)
    db.flush()
    db.add(CommunityMembership(community_id=community.id, user_id=requester_id, role="OWNER"))
    db.add(CommunityMembership(community_id=community.id, user_id=owner_id))
    db.commit()
    assert len(run_match(client, requester, str(request["id"]))[1]) == 1
    assert len(client.get(f"/api/v1/match-runs/{run['id']}/results",
                          headers=requester).json()["items"]) == 1
    outsider_request = privacy_request(client, outsider)
    assert run_match(client, outsider, str(outsider_request["id"]))[1] == []


def test_privacy_filters_old_results_before_page_size(client: TestClient, db: Session) -> None:
    _, requester = new_user(client, db)
    _, first_owner = new_user(client, db)
    _, second_owner = new_user(client, db)
    first_offer = privacy_offer(client, first_owner, title="Privacy matching A")
    privacy_offer(client, second_owner, title="Privacy matching B")
    request = privacy_request(client, requester)
    run, candidates = run_match(client, requester, str(request["id"]))
    assert len(candidates) == 2
    first_headers = first_owner if first_offer["id"] == candidates[0]["offer_id"] else second_owner
    set_privacy(client, first_headers, version=1, recommendable=False, scope="ANYONE")
    page = client.get(f"/api/v1/match-runs/{run['id']}/results", headers=requester,
                      params={"limit": 1})
    assert page.status_code == 200
    assert len(page.json()["items"]) == 1
    assert page.json()["items"][0]["candidate_id"] != candidates[0]["candidate_id"]
    assert page.json()["has_more"] is False
