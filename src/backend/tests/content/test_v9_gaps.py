"""Endpoints the V9 design needs: 屏蔽名单, 收藏, 我的举报."""

from fastapi.testclient import TestClient
from sqlmodel import Session

from tests.community.test_communities import authenticated_user
from tests.content.test_content_api import create_post, user_id

API = "/api/v1"


def test_block_list_and_unblock(client: TestClient, db: Session) -> None:
    _, me = authenticated_user(client, db)
    other, other_headers = authenticated_user(client, db)
    assert client.get(f"{API}/blocks", headers=me).json() == []
    assert (
        client.post(
            f"{API}/blocks", headers=me, json={"user_id": str(other.id)}
        ).status_code
        == 204
    )
    listed = client.get(f"{API}/blocks", headers=me).json()
    assert [item["user_id"] for item in listed] == [str(other.id)]
    assert client.get(f"{API}/blocks", headers=other_headers).json() == []
    for _ in range(2):
        assert client.delete(f"{API}/blocks/{other.id}", headers=me).status_code == 204
    assert client.get(f"{API}/blocks", headers=me).json() == []


def test_bookmarked_posts_follow_visibility(client: TestClient, db: Session) -> None:
    _, author = authenticated_user(client, db)
    _, reader = authenticated_user(client, db)
    first = create_post(client, author)
    second = create_post(client, author)
    create_post(client, author)
    for post in (first, second):
        assert (
            client.post(
                f"{API}/posts/{post['id']}:bookmark", headers=reader
            ).status_code
            == 204
        )
    saved = client.get(f"{API}/posts/bookmarked", headers=reader).json()
    assert [post["id"] for post in saved] == [second["id"], first["id"]]
    page = client.get(
        f"{API}/posts/bookmarked",
        headers=reader,
        params={"limit": 1, "cursor": second["id"]},
    ).json()
    assert [post["id"] for post in page] == [first["id"]]
    assert (
        client.post(
            f"{API}/blocks",
            headers=reader,
            json={"user_id": str(user_id(client, author))},
        ).status_code
        == 204
    )
    assert client.get(f"{API}/posts/bookmarked", headers=reader).json() == []


def test_my_reports(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    _, author = authenticated_user(client, db)
    post = create_post(client, author)
    report = client.post(
        f"{API}/posts/{post['id']}/reports",
        headers=superuser_token_headers,
        json={"reason_code": "SPAM", "details": "重复广告"},
    )
    assert report.status_code == 201, report.text
    mine = client.get(
        f"{API}/content-reports/mine", headers=superuser_token_headers
    ).json()
    assert report.json()["id"] in [item["id"] for item in mine]
    assert client.get(f"{API}/content-reports/mine", headers=author).json() == []
