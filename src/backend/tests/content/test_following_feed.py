"""发现 › 关注 feed, 推荐关注, and 互相关注 → direct 私信."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session

from app.agent.models import UserBlock
from app.content.profiles import PublicProfile, PublicProfileTag
from app.core.db import engine
from app.models import User
from tests.content.test_content_api import create_post
from tests.content.test_follows import follow
from tests.marketplace.test_marketplace import new_user

API = "/api/v1"


def page(db: Session, user_id: uuid.UUID, **kw: object) -> str:
    handle = f"f{uuid.uuid4().hex[:12]}"
    values: dict[str, object] = {
        "user_id": user_id,
        "handle": handle,
        "display_name": f"同学{handle[-4:]}",
        "visibility": "PUBLIC",
        "search_visible": True,
        "recommend_visible": True,
    }
    values.update(kw)
    db.add(PublicProfile(**values))
    db.commit()
    return handle


def feed_ids(
    client: TestClient, headers: dict[str, str], **params: object
) -> list[str]:
    response = client.get(f"{API}/feed/following", headers=headers, params=params)
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()]


def test_following_feed_visibility_blocks_and_paging(
    client: TestClient, db: Session
) -> None:
    me_id, me = new_user(client, db)
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    other_id, other = new_user(client, db)
    page(db, a_id)
    assert feed_ids(client, me) == []
    follow(client, me, a_id)
    follow(client, me, b_id)
    pub = [create_post(client, a, body=f"公开 {i}") for i in range(3)]
    mutual_only = create_post(client, a, body="仅互关", visibility="MUTUAL")
    self_only = create_post(client, a, body="仅自己", visibility="SELF")
    except_me = create_post(
        client, a, body="不给我看", visibility="EXCEPT", audience_user_ids=[str(me_id)]
    )
    b_post = create_post(client, b, body="b 的帖子")
    not_followed = create_post(client, other, body="没关注的人")
    mine = create_post(client, me, body="我自己的")
    ids = feed_ids(client, me, limit=50)
    assert ids == [b_post["id"], *[p["id"] for p in reversed(pub)]]
    for hidden in (mutual_only, self_only, except_me, not_followed, mine):
        assert hidden["id"] not in ids
    # mutual unlocks MUTUAL posts
    follow(client, a, me_id)
    assert mutual_only["id"] in feed_ids(client, me, limit=50)
    # paging: newest first, no overlap, nothing skipped
    seen: list[str] = []
    cursor = None
    while True:
        response = client.get(
            f"{API}/feed/following",
            headers=me,
            params={"limit": 2, **({"cursor": cursor} if cursor else {})},
        )
        items = response.json()
        seen += [item["id"] for item in items]
        if len(items) < 2:
            break
        cursor = items[-1]["cursor"]
    assert seen == feed_ids(client, me, limit=50)
    # same shape as GET /posts/{id} (the batched builder must not drift from post_public)
    first = client.get(f"{API}/feed/following", headers=me, params={"limit": 50}).json()
    for item in first:
        single = client.get(f"{API}/posts/{item['id']}", headers=me).json()
        item.pop("cursor"), single.pop("cursor", None)
        assert item == single
    # a block either way hides the author even while the follow row is still there
    db.add(UserBlock(blocker_id=b_id, blocked_id=me_id))
    db.commit()
    assert b_post["id"] not in feed_ids(client, me, limit=50)
    # deactivated authors drop out
    user = db.get(User, a_id)
    assert user is not None
    user.is_active = False
    db.add(user)
    db.commit()
    assert feed_ids(client, me, limit=50) == []


def test_following_feed_fixed_query_count(client: TestClient, db: Session) -> None:
    me_id, me = new_user(client, db)
    authors = [new_user(client, db) for _ in range(3)]
    for author_id, headers in authors:
        follow(client, me, author_id)
        create_post(client, headers, body="一条 #话题")

    def count(n: int) -> int:
        calls = 0

        def hook(*_: object) -> None:
            nonlocal calls
            calls += 1

        event.listen(engine, "before_cursor_execute", hook)
        try:
            assert len(feed_ids(client, me, limit=n)) == n
        finally:
            event.remove(engine, "before_cursor_execute", hook)
        return calls

    small = count(1)
    for _ in range(6):
        author_id, headers = authors[0]
        create_post(client, headers, body="更多")
    assert count(8) == small


def test_follow_suggestions(client: TestClient, db: Session) -> None:
    me_id, me = new_user(client, db)
    page(db, me_id, institution="华中科技大学")
    db.add(PublicProfileTag(user_id=me_id, text="机器人", normalized_tag="机器人"))
    school_id, _ = new_user(client, db)
    page(db, school_id, institution="华中科技大学 ")
    tag_id, _ = new_user(client, db)
    page(db, tag_id, institution="别的学校")
    db.add(PublicProfileTag(user_id=tag_id, text="机器人", normalized_tag="机器人"))
    hidden_id, _ = new_user(client, db)
    page(db, hidden_id, institution="华中科技大学", recommend_visible=False)
    blocked_id, _ = new_user(client, db)
    page(db, blocked_id, institution="华中科技大学")
    db.add(UserBlock(blocker_id=blocked_id, blocked_id=me_id))
    followed_id, _ = new_user(client, db)
    page(db, followed_id, institution="华中科技大学")
    db.commit()
    follow(client, me, followed_id)
    response = client.get(
        f"{API}/feed/following/suggestions", headers=me, params={"limit": 20}
    )
    assert response.status_code == 200, response.text
    items = response.json()
    ids = [item["user_id"] for item in items]
    assert ids[0] == str(school_id) and items[0]["reason"] == "同校"
    assert ids[1] == str(tag_id) and items[1]["reason"] == "共同标签「机器人」"
    for gone in (me_id, hidden_id, blocked_id, followed_id):
        assert str(gone) not in ids


def test_mutual_follow_opens_dm_one_way_does_not(
    client: TestClient, db: Session
) -> None:
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    page(db, b_id)
    # no follow: refused; following is enough to DM (12-12)
    refused = client.post(f"{API}/contacts/mutual/{b_id}", headers=a)
    assert refused.status_code == 403 and refused.json()["code"] == "FOLLOW_REQUIRED"
    follow(client, a, b_id)
    one_way = client.post(f"{API}/contacts/mutual/{b_id}", headers=a)
    assert one_way.status_code == 200, one_way.text
    follow(client, b, a_id)
    opened = client.post(f"{API}/contacts/mutual/{b_id}", headers=a)
    assert opened.status_code == 200, opened.text
    contact = opened.json()
    assert contact["status"] == "ACCEPTED" and contact["conversation_id"]
    # idempotent from either side: the same conversation
    again = client.post(f"{API}/contacts/mutual/{a_id}", headers=b).json()
    assert (
        again["conversation_id"] == contact["conversation_id"]
        and again["id"] == contact["id"]
    )
    sent = client.post(
        f"{API}/conversations/{contact['conversation_id']}/messages",
        headers=b,
        json={"content": "互关了，直接聊", "client_message_id": str(uuid.uuid4())},
    )
    assert sent.status_code in (200, 201), sent.text
    listed = client.get(
        f"{API}/conversations/{contact['conversation_id']}/messages", headers=a
    )
    assert listed.status_code == 200
    # a pending request from before turns into the accepted contact
    c_id, c = new_user(client, db)
    d_id, d = new_user(client, db)
    d_handle = page(db, d_id)
    assert (
        client.post(
            f"{API}/contacts/requests", headers=c, json={"handle": d_handle}
        ).status_code
        == 201
    )
    follow(client, c, d_id)
    follow(client, d, c_id)
    upgraded = client.post(f"{API}/contacts/mutual/{c_id}", headers=d).json()
    assert upgraded["status"] == "ACCEPTED" and upgraded["conversation_id"]
    # blocks win over mutual follows
    e_id, e = new_user(client, db)
    f_id, f = new_user(client, db)
    follow(client, e, f_id)
    follow(client, f, e_id)
    db.add(UserBlock(blocker_id=f_id, blocked_id=e_id))
    db.commit()
    assert client.post(f"{API}/contacts/mutual/{f_id}", headers=e).status_code == 404
    assert client.post(f"{API}/contacts/mutual/{e_id}", headers=e).status_code == 404
