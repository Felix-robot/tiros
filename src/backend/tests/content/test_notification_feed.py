"""12-12 CTO: 联系人 = 互相关注, and a 通知 page (GET /notifications/feed)."""

import uuid

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session, col, select

from app.agent.models import OutboxEvent, UserBlock
from app.content.models import Follow
from app.core.db import engine
from app.worker import handle_outbox_event
from tests.content.test_content_api import create_post
from tests.content.test_following_feed import page
from tests.marketplace.test_marketplace import new_user

API = "/api/v1"


def follow(client: TestClient, headers: dict[str, str], target: uuid.UUID) -> None:
    assert client.put(f"{API}/users/{target}/follow", headers=headers).status_code == 200


def deliver(db: Session) -> None:
    db.expire_all()
    for item in db.exec(select(OutboxEvent).where(OutboxEvent.status == "PENDING")).all():
        try:
            handle_outbox_event(db, item)
        except ValueError:
            db.rollback()
            continue
        item.status = "PUBLISHED"
        db.add(item)
        db.commit()


def comment(client: TestClient, headers: dict[str, str], post_id: str, body: str) -> None:
    r = client.post(
        f"{API}/posts/{post_id}/comments",
        headers=headers,
        json={"client_comment_id": str(uuid.uuid4()), "body": body},
    )
    assert r.status_code == 201, r.text


def test_feed_lists_follows_and_comments_with_actor_and_read_all(
    client: TestClient, db: Session
) -> None:
    me_id, me = new_user(client, db)
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    page(db, a_id, display_name="小甲")
    follow(client, a, me_id)
    post = create_post(client, me, body="周末一起\n做 Demo 吗")
    comment(client, b, str(post["id"]), "我来！")
    deliver(db)

    assert client.get(f"{API}/notifications/unread", headers=me).json() == {"unread": 2, "social": 1, "posts": 1, "has_social": True}
    social = client.get(f"{API}/notifications/feed?group=social", headers=me).json()
    assert [i["event_type"] for i in social["items"]] == ["user.followed"]
    feed = client.get(f"{API}/notifications/feed", headers=me).json()
    kinds = [i["event_type"] for i in feed["items"]]
    assert kinds == ["post.commented", "user.followed"] and feed["unread"] == 2
    commented, followed = feed["items"]
    assert commented["actor_id"] == str(b_id) and commented["comment_excerpt"] == "我来！"
    assert commented["post_id"] == post["id"] and commented["post_excerpt"] == "周末一起 做 Demo 吗"
    assert followed["actor_id"] == str(a_id) and followed["actor_name"] == "小甲"
    assert followed["follows_me"] is True and followed["i_follow"] is False
    # 回关 → the row turns mutual
    follow(client, me, a_id)
    again = client.get(f"{API}/notifications/feed", headers=me).json()["items"][1]
    assert again["i_follow"] is True
    # chat notices stay in 消息
    assert all(i["event_type"] != "message.created" for i in feed["items"])
    # opening 通知 marks all read
    assert client.post(f"{API}/notifications/me:read_all", headers=me).json()["unread"] == 0
    assert client.get(f"{API}/notifications/unread", headers=me).json() == {"unread": 0, "social": 0, "posts": 0, "has_social": True}
    assert all(i["read_at"] for i in client.get(f"{API}/notifications/feed", headers=me).json()["items"])
    # someone I blocked later disappears from the list
    db.add(UserBlock(blocker_id=me_id, blocked_id=b_id))
    db.commit()
    left = client.get(f"{API}/notifications/feed", headers=me).json()["items"]
    assert [i["actor_id"] for i in left] == [str(a_id)]


def test_feed_pages_without_n_plus_one(client: TestClient, db: Session) -> None:
    me_id, me = new_user(client, db)
    for _ in range(7):
        uid, h = new_user(client, db)
        page(db, uid)
        follow(client, h, me_id)
    deliver(db)

    def count(url: str) -> tuple[int, dict[str, object]]:
        seen: list[str] = []

        def hook(*args: object) -> None:
            seen.append(str(args[2]))

        event.listen(engine, "before_cursor_execute", hook)
        try:
            body = client.get(url, headers=me).json()
        finally:
            event.remove(engine, "before_cursor_execute", hook)
        return len(seen), body

    small, first = count(f"{API}/notifications/feed?limit=2")
    big, whole = count(f"{API}/notifications/feed?limit=7")
    assert len(whole["items"]) == 7 and big == small
    assert first["next_cursor"]
    rest = client.get(
        f"{API}/notifications/feed?limit=5&cursor={first['next_cursor']}", headers=me
    ).json()
    ids = [i["id"] for i in first["items"]] + [i["id"] for i in rest["items"]]
    assert ids == [i["id"] for i in whole["items"]] and rest["next_cursor"] is None


def test_mutual_follow_is_the_contact(client: TestClient, db: Session) -> None:
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    handle = page(db, b_id)
    # no follow: no DM; one-way follow is not in the mutual list
    assert client.post(f"{API}/contacts/mutual/{b_id}", headers=a).status_code == 403
    follow(client, a, b_id)
    assert client.get(f"{API}/users/{a_id}/following?mutual=true", headers=a).json()["items"] == []
    follow(client, b, a_id)
    listed = client.get(f"{API}/users/{a_id}/following?mutual=true", headers=a).json()["items"]
    assert [i["user_id"] for i in listed] == [str(b_id)]
    assert client.get(f"{API}/users/{a_id}/follows/summary", headers=a).json()["mutual_count"] == 1
    opened = client.post(f"{API}/contacts/mutual/{b_id}", headers=a).json()
    cid = opened["conversation_id"]
    # unfollowing later keeps the conversation usable
    assert client.delete(f"{API}/users/{b_id}/follow", headers=a).status_code == 200
    sent = client.post(
        f"{API}/conversations/{cid}/messages",
        headers=b,
        json={"client_message_id": str(uuid.uuid4()), "content": "还在吗"},
    )
    assert sent.status_code == 201, sent.text
    # an old client's 联系人申请 is a follow; accepting makes it mutual
    c_id, c = new_user(client, db)
    rel = client.post(f"{API}/contacts/requests", headers=c, json={"handle": handle})
    assert rel.status_code == 201, rel.text
    db.expire_all()
    assert db.exec(select(Follow).where(Follow.follower_id == c_id, Follow.followee_id == b_id)).first()
    ok = client.post(
        f"{API}/contacts/{rel.json()['id']}:accept", headers={**b, "If-Match": "1"}
    )
    assert ok.status_code == 200, ok.text
    db.expire_all()
    back = db.exec(
        select(Follow).where(Follow.follower_id == b_id, col(Follow.followee_id) == c_id)
    ).first()
    assert back is not None


def test_migration_turns_contacts_into_follows(client: TestClient, db: Session) -> None:
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    from app.messaging.models import ContactRelation

    users = [new_user(client, db)[0] for _ in range(6)]
    a, b, c, d, e, f = users

    def rel(x: uuid.UUID, y: uuid.UUID, status: str) -> None:
        low, high = sorted((x, y), key=lambda v: v.int)
        db.add(ContactRelation(user_low_id=low, user_high_id=high, requester_id=x, recipient_id=y, status=status))

    rel(a, b, "ACCEPTED")
    rel(c, d, "PENDING")
    rel(e, f, "ACCEPTED")
    db.add(UserBlock(blocker_id=f, blocked_id=e))
    db.add(Follow(follower_id=a, followee_id=b))  # already there: kept, not duplicated
    db.commit()
    path = Path(__file__).parents[2] / "app/alembic/versions/fol2c0a1b2c3_contacts_to_mutual_follows.py"
    spec = importlib.util.spec_from_file_location("mig_fol", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with engine.connect() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            module.upgrade()
        conn.commit()
    db.expire_all()
    pairs = {
        (r.follower_id, r.followee_id)
        for r in db.exec(select(Follow).where(col(Follow.follower_id).in_(users))).all()
    }
    assert pairs == {(a, b), (b, a), (c, d)}


def test_guide_done_is_kept_on_the_account(client: TestClient, db: Session) -> None:
    _, a = new_user(client, db)
    assert client.get(f"{API}/privacy/me", headers=a).json()["guide_done"] is False
    assert client.post(f"{API}/privacy/me/guide-done", headers=a).status_code == 204
    assert client.post(f"{API}/privacy/me/guide-done", headers=a).status_code == 204
    assert client.get(f"{API}/privacy/me", headers=a).json()["guide_done"] is True


def test_mutual_follow_opens_chat_with_one_greeting(client: TestClient, db: Session) -> None:
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    page(db, a_id)
    page(db, b_id)
    follow(client, a, b_id)
    assert client.get(f"{API}/conversations", headers=a).json() == []
    follow(client, b, a_id)  # b follows second: b greets
    convs = client.get(f"{API}/conversations", headers=a).json()
    assert len(convs) == 1
    msgs = client.get(f"{API}/conversations/{convs[0]['id']}/messages", headers=a).json()
    assert [(m["sender_id"], m["content"]) for m in msgs] == [(str(b_id), "我们已经互相关注了，开始聊天吧")]
    # unfollow and follow again: no second greeting
    assert client.delete(f"{API}/users/{a_id}/follow", headers=b).status_code == 200
    follow(client, b, a_id)
    msgs = client.get(f"{API}/conversations/{convs[0]['id']}/messages", headers=a).json()
    assert len(msgs) == 1
