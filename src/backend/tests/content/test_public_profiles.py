import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.agent.models import UserBlock
from tests.content.test_content_api import create_post, user_id
from tests.marketplace.test_marketplace import new_user


def test_public_profile_requires_opt_in_and_version(
    client: TestClient, db: Session,
) -> None:
    _, owner = new_user(client, db)
    _, viewer = new_user(client, db)
    handle = "tiros" + uuid.uuid4().hex[:10]
    payload = {"handle": handle, "display_name": "项目伙伴", "bio": "擅长前端",
               "institution": "  武汉大学  ",
               "visibility": "PRIVATE", "search_visible": True, "recommend_visible": True}
    created = client.put("/api/v1/profiles/me/public", headers=owner, json=payload)
    assert created.status_code == 200, created.text
    # Stored as chosen; a PRIVATE page is still found by nobody.
    assert created.json()["search_visible"] is True
    assert created.json()["recommend_visible"] is True
    assert created.json()["institution"] == "武汉大学"
    assert client.get(f"/api/v1/profiles/{handle}", headers=viewer).status_code == 404
    assert client.get("/api/v1/search/people", headers=viewer,
                      params={"q": "武汉大学"}).json() == []
    assert client.put("/api/v1/profiles/me/public", headers=owner, json=payload).status_code == 428
    assert client.put("/api/v1/profiles/me/public", headers={**owner, "If-Match": '"2"'},
                      json=payload).status_code == 412
    payload["visibility"] = "PUBLIC"
    payload["search_visible"] = False
    updated = client.put("/api/v1/profiles/me/public", headers={**owner, "If-Match": '"1"'}, json=payload)
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert updated.json()["recommend_visible"] is False
    public_profile = client.get(f"/api/v1/profiles/{handle}", headers=viewer)
    assert public_profile.status_code == 200
    assert public_profile.json()["institution"] == "武汉大学"
    assert client.get("/api/v1/search/people", headers=viewer,
                      params={"q": handle}).json() == []
    assert client.get("/api/v1/search/people", headers=viewer,
                      params={"q": "武汉大学"}).json() == []
    payload["search_visible"] = True
    assert client.put("/api/v1/profiles/me/public", headers={**owner, "If-Match": '"2"'},
                      json=payload).status_code == 200
    assert len(client.get("/api/v1/search/people", headers=viewer,
                          params={"q": handle}).json()) == 1
    assert len(client.get("/api/v1/search/people", headers=viewer,
                          params={"q": "武汉大学"}).json()) == 1
    assert client.get("/api/v1/search/people", headers=viewer,
                      params={"q": "%"}).json() == []
    assert client.put("/api/v1/profiles/me/public", headers=viewer,
                      json=payload).status_code == 409


def test_tags_are_explicit_and_block_hides_profile(
    client: TestClient, db: Session,
) -> None:
    _, owner = new_user(client, db)
    _, viewer = new_user(client, db)
    handle = "person" + uuid.uuid4().hex[:10]
    created = client.put("/api/v1/profiles/me/public", headers=owner, json={
        "handle": handle, "display_name": "公开成员", "visibility": "PUBLIC",
        "search_visible": True,
    })
    assert created.status_code == 200
    assert created.json()["tags"] == []
    tag = client.post("/api/v1/profiles/me/tags", headers=owner, json={"text": "React"})
    assert tag.status_code == 201
    repeat = client.post("/api/v1/profiles/me/tags", headers=owner, json={"text": "react"})
    assert repeat.json()["id"] == tag.json()["id"]
    assert client.get(f"/api/v1/profiles/{handle}", headers=viewer).json()["tags"][0]["text"] == "React"
    assert client.delete(f"/api/v1/profiles/me/tags/{tag.json()['id']}", headers=viewer).status_code == 404
    block = UserBlock(blocker_id=user_id(client, owner), blocked_id=user_id(client, viewer))
    db.add(block)
    db.commit()
    try:
        assert client.get(f"/api/v1/profiles/{handle}", headers=viewer).status_code == 404
        assert client.get("/api/v1/search/people", headers=viewer,
                          params={"q": handle}).json() == []
    finally:
        db.delete(block)
        db.commit()
    assert client.delete(f"/api/v1/profiles/me/tags/{tag.json()['id']}", headers=owner).status_code == 204


def test_profile_content_respects_post_visibility_and_reply_opt_in(
    client: TestClient, db: Session,
) -> None:
    _, owner = new_user(client, db)
    _, viewer = new_user(client, db)
    handle = "writer" + uuid.uuid4().hex[:10]
    profile_data: dict[str, str | bool] = {"handle": handle, "display_name": "写作者", "visibility": "PUBLIC"}
    assert client.put("/api/v1/profiles/me/public", headers=owner, json=profile_data).status_code == 200
    public = create_post(client, owner, body="公开帖子")
    private = create_post(client, owner, body="联系人帖子", visibility="CONTACTS")
    route = f"/api/v1/profiles/{handle}"
    posts = client.get(route + "/posts", headers=viewer)
    assert posts.status_code == 200
    assert public["id"] in {post["id"] for post in posts.json()}
    assert private["id"] not in {post["id"] for post in posts.json()}
    assert client.get(route + "/posts", headers=viewer,
                      params={"cursor": private["id"]}).status_code == 404
    comment = client.post(f"/api/v1/posts/{public['id']}/comments", headers=owner,
                          json={"client_comment_id": str(uuid.uuid4()), "body": "公开回复"})
    assert comment.status_code == 201
    assert client.get(route + "/replies", headers=viewer).status_code == 404
    profile_data["reply_history_visible"] = True
    assert client.put("/api/v1/profiles/me/public", headers={**owner, "If-Match": '"1"'},
                      json=profile_data).status_code == 200
    replies = client.get(route + "/replies", headers=viewer)
    assert replies.status_code == 200
    assert [reply["id"] for reply in replies.json()] == [comment.json()["id"]]
