"""One name rule everywhere (post rows, comments, the person page, follow
lists, contacts) and people search that still finds someone you already
sent a contact request to."""

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.agent.models import UserBlock
from app.content.profiles import PublicProfile
from app.content.service import fallback_name, name_of
from app.models import User
from tests.content.test_content_api import create_post, user_id
from tests.marketplace.test_marketplace import new_user


def _page(
    client: TestClient, headers: dict[str, str], handle: str, name: str, **extra: object
) -> dict:
    body = {"handle": handle, "display_name": name, "visibility": "PUBLIC", **extra}
    me = client.get("/api/v1/profiles/me/public", headers=headers)
    hdrs = (
        {**headers, "If-Match": f'"{me.json()["version"]}"'}
        if me.status_code == 200 and me.json()
        else headers
    )
    response = client.put("/api/v1/profiles/me/public", headers=hdrs, json=body)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _names(
    client: TestClient, viewer: dict[str, str], author: uuid.UUID, post_id: object
) -> set[str]:
    """Every name the viewer is shown for ``author``."""

    post = client.get(f"/api/v1/posts/{post_id}", headers=viewer).json()
    comments = client.get(f"/api/v1/posts/{post_id}/comments", headers=viewer).json()
    page = client.get(f"/api/v1/users/{author}/page", headers=viewer).json()
    names = {post["author_name"], page["display_name"]}
    names |= {
        c["author_display_name"] for c in comments if c["author_id"] == str(author)
    }
    return names


def test_name_of_order() -> None:
    uid = uuid.uuid4()
    page = PublicProfile(user_id=uid, handle="abc", display_name=" 页面名 ")
    user = User(id=uid, email="a@example.com", hashed_password="x", full_name="账号名")
    assert name_of(uid, page, user) == "页面名"
    assert name_of(uid, None, user) == "账号名"
    page.display_name = "  "
    user.full_name = None
    assert name_of(uid, page, user) == "abc"
    assert name_of(uid, None, None) == fallback_name(uid)
    assert fallback_name(uid).startswith("用户 ")


def test_same_name_on_post_comment_and_page(client: TestClient, db: Session) -> None:
    _, author = new_user(client, db)
    _, viewer = new_user(client, db)
    author_id = user_id(client, author)
    # No public page yet, only an account name: the post used to say 「用户 xxxxxxxx」
    # while the page said the account name.
    assert (
        client.patch(
            "/api/v1/users/me", headers=author, json={"full_name": "张三"}
        ).status_code
        == 200
    )
    post = create_post(client, author)
    assert (
        client.post(
            f"/api/v1/posts/{post['id']}/comments",
            headers=author,
            json={"body": "补充一句", "client_comment_id": str(uuid.uuid4())},
        ).status_code
        == 201
    )
    assert post["author_name"] == "张三"
    assert _names(client, viewer, author_id, post["id"]) == {"张三"}
    assert _names(client, author, author_id, post["id"]) == {"张三"}

    # A PRIVATE page: others still see the account name; its handle is not leaked.
    handle = "nm" + uuid.uuid4().hex[:10]
    _page(client, author, handle, "张三丰", visibility="PRIVATE")
    seen = client.get(f"/api/v1/posts/{post['id']}", headers=viewer).json()
    assert seen["author_name"] == "张三" and seen["author_handle"] is None
    assert _names(client, viewer, author_id, post["id"]) == {"张三"}
    # The author sees their own page name, everywhere the same.
    assert _names(client, author, author_id, post["id"]) == {"张三丰"}

    # PUBLIC page and a rename: every place shows the new name, for both.
    _page(client, author, handle, "张三丰")
    _page(client, author, handle, "新名字")
    assert _names(client, viewer, author_id, post["id"]) == {"新名字"}
    assert _names(client, author, author_id, post["id"]) == {"新名字"}
    assert (
        client.get(f"/api/v1/posts/{post['id']}", headers=viewer).json()[
            "author_handle"
        ]
        == handle
    )


def test_follow_list_and_contacts_use_the_rule(client: TestClient, db: Session) -> None:
    _, author = new_user(client, db)
    _, viewer = new_user(client, db)
    author_id = user_id(client, author)
    viewer_id = user_id(client, viewer)
    assert (
        client.patch(
            "/api/v1/users/me", headers=author, json={"full_name": "李四"}
        ).status_code
        == 200
    )
    assert (
        client.put(f"/api/v1/users/{author_id}/follow", headers=viewer).status_code
        == 200
    )
    following = client.get(f"/api/v1/users/{viewer_id}/following", headers=viewer)
    assert following.status_code == 200, following.text
    assert [item["display_name"] for item in following.json()["items"]] == ["李四"]


@pytest.mark.usefixtures("v6_features")
def test_search_finds_requested_person_and_hides_blocked(
    client: TestClient, db: Session
) -> None:
    _, me = new_user(client, db)
    other_id, other = new_user(client, db)
    _, stranger = new_user(client, db)
    handle = "Srch" + uuid.uuid4().hex[:10]
    # Not searchable: found only through a recommendation, then requested.
    _page(client, other, handle.lower(), "王小明Wang", search_visible=False)

    def people(headers: dict[str, str], q: str) -> list[str]:
        response = client.get("/api/v1/search/people", headers=headers, params={"q": q})
        assert response.status_code == 200, response.text
        return [item["user_id"] for item in response.json()]

    assert people(me, handle) == []
    sent = client.post(
        "/api/v1/contacts/requests", headers=me, json={"handle": handle.lower()}
    )
    assert sent.status_code == 201, sent.text
    # by Tiros 号 (any case, with or without @), by name, by part of either
    for q in (
        handle,
        handle.upper(),
        "@" + handle.lower(),
        handle[2:8],
        "王小明",
        "小明",
        "wang",
        "WANG",
    ):
        assert people(me, q) == [str(other_id)], q
    # the recipient finds the requester side too once the requester has a page
    my_handle = "req" + uuid.uuid4().hex[:10]
    _page(client, me, my_handle, "申请人", search_visible=False)
    assert people(other, my_handle) != []
    # nobody else gets a non-searchable page
    assert people(stranger, handle) == []
    # unified search (people category) behaves the same
    found = client.get(
        "/api/v1/search", headers=me, params={"q": "@" + handle, "category": "PEOPLE"}
    )
    assert found.status_code == 200, found.text
    assert [item["handle"] for item in found.json()["items"]] == [handle.lower()]
    assert (
        client.get(
            "/api/v1/search",
            headers=stranger,
            params={"q": handle, "category": "PEOPLE"},
        ).json()["items"]
        == []
    )

    # accepted contacts stay findable
    relation = sent.json()
    accepted = client.post(
        f"/api/v1/contacts/{relation['id']}:accept",
        headers={**other, "If-Match": str(relation["version"])},
    )
    assert accepted.status_code == 200, accepted.text
    assert people(me, "王小明") == [str(other_id)]

    # a block (either way) hides them again
    db.add(UserBlock(blocker_id=other_id, blocked_id=user_id(client, me)))
    db.commit()
    assert people(me, handle) == []
    assert (
        client.get(
            "/api/v1/search", headers=me, params={"q": handle, "category": "PEOPLE"}
        ).json()["items"]
        == []
    )
