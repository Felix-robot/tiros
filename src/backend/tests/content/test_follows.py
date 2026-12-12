import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.agent.models import OutboxEvent, UserBlock
from app.content.models import Follow
from app.content.profiles import PublicProfile
from app.notifications.models import UserNotification
from app.worker import handle_outbox_event
from tests.content.test_content_api import create_post
from tests.marketplace.test_marketplace import new_user

API = "/api/v1"


def follow(
    client: TestClient, headers: dict[str, str], target: uuid.UUID
) -> dict[str, object]:
    response = client.put(f"{API}/users/{target}/follow", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def summary(
    client: TestClient, headers: dict[str, str], target: uuid.UUID
) -> dict[str, object]:
    response = client.get(f"{API}/users/{target}/follows/summary", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def set_follows_visibility(
    client: TestClient, headers: dict[str, str], value: str
) -> None:
    current = client.get(f"{API}/privacy/me", headers=headers)
    body = current.json()
    response = client.put(
        f"{API}/privacy/me",
        headers={**headers, "If-Match": current.headers["etag"]},
        json={
            "tiros_recommendable": body["tiros_recommendable"],
            "invitation_scope": body["invitation_scope"],
            "follows_visibility": value,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["follows_visibility"] == value


def listed(
    client: TestClient, headers: dict[str, str], owner: uuid.UUID, kind: str
) -> list[str]:
    response = client.get(f"{API}/users/{owner}/{kind}", headers=headers)
    assert response.status_code == 200, response.text
    return [item["user_id"] for item in response.json()["items"]]


def test_follow_unfollow_idempotent_and_summary(
    client: TestClient, db: Session
) -> None:
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    assert (
        client.put(f"{API}/users/{a_id}/follow", headers=a).json()["code"]
        == "CANNOT_FOLLOW_SELF"
    )
    assert (
        client.put(f"{API}/users/{uuid.uuid4()}/follow", headers=a).status_code == 404
    )
    first = follow(client, a, b_id)
    assert first == {
        "user_id": str(b_id),
        "following_count": 0,
        "followers_count": 1,
        "mutual_count": 0,
        "i_follow": True,
        "follows_me": False,
        "mutual": False,
    }
    assert follow(client, a, b_id) == first
    assert len(db.exec(select(Follow).where(Follow.follower_id == a_id)).all()) == 1
    assert summary(client, b, a_id) == {
        "user_id": str(a_id),
        "following_count": 1,
        "followers_count": 0,
        "mutual_count": 0,
        "i_follow": False,
        "follows_me": True,
        "mutual": False,
    }
    follow(client, b, a_id)
    assert summary(client, a, b_id)["mutual"] is True
    own = summary(client, a, a_id)
    assert (
        own["following_count"] == 1
        and own["followers_count"] == 1
        and own["mutual"] is False
    )
    for _ in range(2):
        gone = client.delete(f"{API}/users/{b_id}/follow", headers=a)
        assert gone.status_code == 200
        assert gone.json()["i_follow"] is False and gone.json()["follows_me"] is True
    assert summary(client, b, b_id)["followers_count"] == 0


def test_block_prevents_and_removes_follows(client: TestClient, db: Session) -> None:
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    follow(client, a, b_id)
    follow(client, b, a_id)
    assert (
        client.post(f"{API}/blocks", headers=b, json={"user_id": str(a_id)}).status_code
        == 204
    )
    assert (
        db.exec(select(Follow).where(col(Follow.follower_id).in_([a_id, b_id]))).all()
        == []
    )
    for headers, target in ((a, b_id), (b, a_id)):
        refused = client.put(f"{API}/users/{target}/follow", headers=headers)
        assert refused.status_code == 404 and refused.json()["code"] == "USER_NOT_FOUND"
        assert (
            client.get(
                f"{API}/users/{target}/follows/summary", headers=headers
            ).status_code
            == 404
        )
    # A third user's lists hide blocked users from the viewer.
    c_id, c = new_user(client, db)
    follow(client, a, c_id)
    follow(client, b, c_id)
    assert str(b_id) not in listed(client, a, c_id, "followers")
    assert str(a_id) in listed(client, a, c_id, "followers")


def test_follow_list_visibility_and_pagination(client: TestClient, db: Session) -> None:
    owner_id, owner = new_user(client, db)
    mutual_id, mutual = new_user(client, db)
    fan_id, fan = new_user(client, db)
    _, stranger = new_user(client, db)
    db.add(
        PublicProfile(
            user_id=mutual_id,
            handle=f"m{uuid.uuid4().hex[:12]}",
            display_name="互关好友",
            visibility="PUBLIC",
        )
    )
    db.commit()
    follow(client, owner, mutual_id)
    follow(client, mutual, owner_id)
    follow(client, fan, owner_id)
    page = client.get(f"{API}/users/{owner_id}/following", headers=stranger).json()
    assert page["next_cursor"] is None
    assert page["items"][0]["display_name"] == "互关好友"
    assert page["items"][0]["handle"].startswith("m")
    assert set(listed(client, stranger, owner_id, "followers")) == {
        str(mutual_id),
        str(fan_id),
    }
    first = client.get(
        f"{API}/users/{owner_id}/followers?limit=1", headers=owner
    ).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = client.get(
        f"{API}/users/{owner_id}/followers?limit=1&cursor={first['next_cursor']}",
        headers=owner,
    ).json()
    assert second["next_cursor"] is None
    assert {first["items"][0]["user_id"], second["items"][0]["user_id"]} == {
        str(mutual_id),
        str(fan_id),
    }
    fan_row = next(
        item
        for item in [*first["items"], *second["items"]]
        if item["user_id"] == str(fan_id)
    )
    assert fan_row["follows_me"] is True and fan_row["i_follow"] is False
    assert (
        client.get(
            f"{API}/users/{owner_id}/followers?cursor=@@", headers=owner
        ).status_code
        == 422
    )

    set_follows_visibility(client, owner, "MUTUAL")
    assert listed(client, mutual, owner_id, "following") == [str(mutual_id)]
    for headers in (fan, stranger):
        denied = client.get(f"{API}/users/{owner_id}/followers", headers=headers)
        assert denied.status_code == 403 and denied.json()["code"] == "FOLLOWS_PRIVATE"
        assert summary(client, headers, owner_id)["followers_count"] == 2
    set_follows_visibility(client, owner, "SELF")
    assert (
        client.get(f"{API}/users/{owner_id}/following", headers=mutual).status_code
        == 403
    )
    assert listed(client, owner, owner_id, "following") == [str(mutual_id)]
    assert summary(client, stranger, owner_id)["following_count"] == 1


def test_post_visibility_matrix(client: TestClient, db: Session) -> None:
    author_id, author = new_user(client, db)
    mutual_id, mutual = new_user(client, db)
    fan_id, fan = new_user(client, db)
    stranger_id, stranger = new_user(client, db)
    only_id, only = new_user(client, db)
    except_id, excluded = new_user(client, db)
    follow(client, author, mutual_id)
    follow(client, mutual, author_id)
    follow(client, fan, author_id)
    posts = {
        "PUBLIC": create_post(client, author, body="可见范围测试", visibility="PUBLIC"),
        "MUTUAL": create_post(client, author, body="可见范围测试", visibility="MUTUAL"),
        "SELF": create_post(client, author, body="可见范围测试", visibility="SELF"),
        "ONLY": create_post(
            client,
            author,
            body="可见范围测试",
            visibility="ONLY",
            audience_user_ids=[str(only_id), str(only_id)],
        ),
        "EXCEPT": create_post(
            client,
            author,
            body="可见范围测试",
            visibility="EXCEPT",
            audience_user_ids=[str(except_id)],
        ),
    }
    assert posts["ONLY"]["audience_user_ids"] == [str(only_id)]
    assert posts["EXCEPT"]["audience_user_ids"] == [str(except_id)]
    assert posts["PUBLIC"]["audience_user_ids"] is None
    expected = {
        "author": (author, {"PUBLIC", "MUTUAL", "SELF", "ONLY", "EXCEPT"}),
        "mutual": (mutual, {"PUBLIC", "MUTUAL", "EXCEPT"}),
        "fan": (fan, {"PUBLIC", "EXCEPT"}),
        "stranger": (stranger, {"PUBLIC", "EXCEPT"}),
        "only": (only, {"PUBLIC", "ONLY", "EXCEPT"}),
        "except": (excluded, {"PUBLIC"}),
    }
    handle = f"a{uuid.uuid4().hex[:12]}"
    db.add(
        PublicProfile(
            user_id=author_id, handle=handle, display_name="作者", visibility="PUBLIC"
        )
    )
    db.commit()
    for name, (headers, allowed) in expected.items():
        for visibility, post in posts.items():
            response = client.get(f"{API}/posts/{post['id']}", headers=headers)
            assert response.status_code == (200 if visibility in allowed else 404), (
                name,
                visibility,
            )
            if response.status_code == 200 and name != "author":
                assert response.json()["audience_user_ids"] is None
            comments = client.get(f"{API}/posts/{post['id']}/comments", headers=headers)
            assert comments.status_code == (200 if visibility in allowed else 404), (
                name,
                visibility,
            )
        # SQL-side filtering: a page of 2 from the author's profile only holds visible posts, and
        # paging through returns exactly the allowed set (nothing leaks, nothing skipped).
        seen: list[str] = []
        cursor: str | None = None
        while True:
            url = f"{API}/profiles/{handle}/posts?limit=2" + (
                f"&cursor={cursor}" if cursor else ""
            )
            page = client.get(url, headers=headers).json()
            seen.extend(item["visibility"] for item in page)
            if len(page) < 2:
                break
            cursor = page[-1]["id"]
        assert sorted(seen) == sorted(allowed), name
        feed_ids = {
            item["id"]
            for item in client.get(f"{API}/feed?limit=50", headers=headers).json()
        }
        assert {post["id"] for post in posts.values()} & feed_ids == {
            posts[v]["id"] for v in allowed
        }
    # A one-way follow from the author does not unlock MUTUAL for the followee.
    follow(client, author, stranger_id)
    assert (
        client.get(f"{API}/posts/{posts['MUTUAL']['id']}", headers=stranger).status_code
        == 404
    )
    # Blocking hides even ONLY/EXCEPT posts the user would otherwise see.
    db.add(UserBlock(blocker_id=author_id, blocked_id=only_id))
    db.commit()
    assert (
        client.get(f"{API}/posts/{posts['ONLY']['id']}", headers=only).status_code
        == 404
    )
    assert (
        client.get(f"{API}/posts/{posts['EXCEPT']['id']}", headers=only).status_code
        == 404
    )


def test_post_audience_validation_and_idempotency(
    client: TestClient, db: Session
) -> None:
    _, author = new_user(client, db)
    other_id, _ = new_user(client, db)
    base = {"client_post_id": str(uuid.uuid4()), "body": "只给你看"}
    assert (
        client.post(
            f"{API}/posts", headers=author, json={**base, "visibility": "ONLY"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{API}/posts",
            headers=author,
            json={**base, "visibility": "PUBLIC", "audience_user_ids": [str(other_id)]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"{API}/posts",
            headers=author,
            json={
                **base,
                "visibility": "ONLY",
                "audience_user_ids": [str(uuid.uuid4()) for _ in range(201)],
            },
        ).status_code
        == 422
    )
    missing = client.post(
        f"{API}/posts",
        headers=author,
        json={**base, "visibility": "ONLY", "audience_user_ids": [str(uuid.uuid4())]},
    )
    assert (
        missing.status_code == 400
        and missing.json()["code"] == "POST_AUDIENCE_USER_NOT_FOUND"
    )
    payload = {**base, "visibility": "ONLY", "audience_user_ids": [str(other_id)]}
    created = client.post(f"{API}/posts", headers=author, json=payload)
    assert created.status_code == 201
    assert (
        client.post(f"{API}/posts", headers=author, json=payload).json()["id"]
        == created.json()["id"]
    )
    conflict = client.post(
        f"{API}/posts", headers=author, json={**payload, "visibility": "EXCEPT"}
    )
    assert conflict.status_code == 409


def test_follow_notification_once(client: TestClient, db: Session) -> None:
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    follow(client, a, b_id)
    follow(client, a, b_id)
    events = db.exec(
        select(OutboxEvent).where(
            OutboxEvent.event_type == "user.followed",
            OutboxEvent.payload["follower_id"].as_string() == str(a_id),
        )
    ).all()
    assert len(events) == 1
    handle_outbox_event(db, events[0])
    db.commit()
    handle_outbox_event(db, events[0])
    db.commit()
    # Unfollow + refollow emits a new event but must not notify the followee a second time.
    client.delete(f"{API}/users/{b_id}/follow", headers=a)
    follow(client, a, b_id)
    db.expire_all()
    again = db.exec(
        select(OutboxEvent).where(
            OutboxEvent.event_type == "user.followed",
            OutboxEvent.payload["follower_id"].as_string() == str(a_id),
        )
    ).all()
    assert len(again) == 2
    for event in again:
        handle_outbox_event(db, event)
    db.commit()
    rows = db.exec(
        select(UserNotification).where(UserNotification.user_id == b_id)
    ).all()
    assert [(row.event_type, row.resource_id) for row in rows] == [
        ("user.followed", a_id)
    ]
    assert any(
        item["event_type"] == "user.followed"
        for item in client.get(f"{API}/notifications/me", headers=b).json()
    )
    # Preference off: a new follower produces no notice.
    assert (
        client.put(
            f"{API}/notifications/preferences/user.followed",
            headers=b,
            json={"enabled": False},
        ).status_code
        == 200
    )
    c_id, c = new_user(client, db)
    follow(client, c, b_id)
    event = db.exec(
        select(OutboxEvent).where(
            OutboxEvent.event_type == "user.followed",
            OutboxEvent.payload["follower_id"].as_string() == str(c_id),
        )
    ).one()
    handle_outbox_event(db, event)
    db.commit()
    assert (
        len(
            db.exec(
                select(UserNotification).where(UserNotification.user_id == b_id)
            ).all()
        )
        == 1
    )
