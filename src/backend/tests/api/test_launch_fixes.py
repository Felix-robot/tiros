"""Round-2 launch fixes found by the screen builders against the real API."""

import time
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import AgentRun, AiTokenUsage, Offer, UserBlock
from app.agent.quota import usage_today
from app.agent.state_machine import RunStatus
from app.community.models import Community
from app.content.models import Post
from app.core.config import settings
from app.persona.insights import maybe_generate_insights
from tests.api.test_security_hardening import agent_session, start_run
from tests.community.test_communities import authenticated_user, create_community
from tests.content.test_content_api import create_post as content_post
from tests.content.test_content_api import user_id
from tests.marketplace.test_marketplace import (
    create_offer,
    create_open_request,
    new_user,
    run_match,
)

API = settings.API_V1_STR


def create_post(
    client: TestClient, headers: dict[str, str], **overrides: Any
) -> dict[str, Any]:
    overrides.setdefault("body", "上线修复测试帖")
    return content_post(client, headers, **overrides)  # type: ignore[return-value]


def public_page(
    client: TestClient, headers: dict[str, str], **fields: Any
) -> tuple[str, dict[str, Any]]:
    handle = "fix" + uuid.uuid4().hex[:12]
    data = {"handle": handle, "display_name": "测试", "visibility": "PUBLIC", **fields}
    saved = client.put(f"{API}/profiles/me/public", headers=headers, json=data)
    assert saved.status_code == 200, saved.text
    return handle, data


# 1. person page and blocks ---------------------------------------------------


def test_person_page_is_hidden_by_a_block_either_way(
    client: TestClient, db: Session
) -> None:
    owner_id, owner = new_user(client, db)
    viewer_id, viewer = new_user(client, db)
    assert client.get(f"{API}/users/{owner_id}/page", headers=viewer).status_code == 200
    for blocker, blocked in ((owner_id, viewer_id), (viewer_id, owner_id)):
        block = UserBlock(blocker_id=blocker, blocked_id=blocked)
        db.add(block)
        db.commit()
        page = client.get(f"{API}/users/{owner_id}/page", headers=viewer)
        assert page.status_code == 404
        assert page.json()["code"] == "USER_NOT_FOUND"
        db.delete(block)
        db.commit()
    # Your own page is never hidden from you.
    assert client.get(f"{API}/users/{owner_id}/page", headers=owner).status_code == 200


# 2-3. cursors and bookmarks --------------------------------------------------


def test_post_lists_page_past_a_deleted_or_hidden_cursor_post(
    client: TestClient, db: Session
) -> None:
    _, author = new_user(client, db)
    _, reader = new_user(client, db)
    handle, _ = public_page(client, author)
    topic = "fix" + uuid.uuid4().hex[:8]
    posts = [
        create_post(client, author, body=f"第 {index} 条 #{topic}")
        for index in range(3)
    ]
    for post in posts:
        assert (
            client.post(
                f"{API}/posts/{post['id']}:bookmark", headers=reader
            ).status_code
            == 204
        )
    lists = {
        "topic": f"{API}/topics/{topic}/posts",
        "profile": f"{API}/profiles/{handle}/posts",
        "bookmarked": f"{API}/posts/bookmarked",
    }
    first_pages = {}
    for name, url in lists.items():
        page = client.get(url, headers=reader, params={"limit": 2})
        assert page.status_code == 200, (name, page.text)
        assert [item["id"] for item in page.json()] == [posts[2]["id"], posts[1]["id"]]
        assert all(item["cursor"] for item in page.json())
        first_pages[name] = page.json()
    # The old cursor (a post id) still works while the post is there.
    old_style = client.get(
        lists["topic"], headers=reader, params={"cursor": posts[1]["id"], "limit": 2}
    )
    assert [item["id"] for item in old_style.json()] == [posts[0]["id"]]

    # The last post shown on page 1 is deleted by its author.
    deleted = client.delete(
        f"{API}/posts/{posts[1]['id']}",
        headers={**author, "If-Match": f'"{posts[1]["version"]}"'},
    )
    assert deleted.status_code in (200, 204), deleted.text
    for name, url in lists.items():
        cursor = first_pages[name][-1]["cursor"]
        nxt = client.get(url, headers=reader, params={"cursor": cursor, "limit": 2})
        assert nxt.status_code == 200, (name, nxt.text)
        assert [item["id"] for item in nxt.json()] == [posts[0]["id"]], name
    feed = client.get(f"{API}/feed", headers=reader, params={"limit": 50})
    mine = [item for item in feed.json() if item["author_id"] == posts[0]["author_id"]]
    assert mine and mine[-1]["id"] == posts[0]["id"]
    rest = client.get(
        f"{API}/feed", headers=reader, params={"cursor": mine[0]["cursor"], "limit": 50}
    )
    assert posts[0]["id"] in {item["id"] for item in rest.json()}
    assert (
        client.get(f"{API}/feed", headers=reader, params={"cursor": "x.y"}).json()[
            "code"
        ]
        == "CURSOR_INVALID"
    )


def test_bookmarks_are_listed_newest_bookmark_first(
    client: TestClient, db: Session
) -> None:
    _, author = new_user(client, db)
    _, reader = new_user(client, db)
    older = create_post(client, author)
    newer = create_post(client, author)
    for post in (newer, older):  # the older post is bookmarked last
        assert (
            client.post(
                f"{API}/posts/{post['id']}:bookmark", headers=reader
            ).status_code
            == 204
        )
    saved = client.get(f"{API}/posts/bookmarked", headers=reader).json()
    assert [item["id"] for item in saved] == [older["id"], newer["id"]]
    second = client.get(
        f"{API}/posts/bookmarked",
        headers=reader,
        params={"cursor": saved[0]["cursor"]},
    ).json()
    assert [item["id"] for item in second] == [newer["id"]]


# 4. accepted connections become contacts ------------------------------------


def accepted_connection(
    client: TestClient, db: Session
) -> tuple[dict[str, str], dict[str, str], dict[str, Any]]:
    _, requester = new_user(client, db)
    _, recipient = new_user(client, db)
    offer = create_offer(client, recipient, title="联系人测试")
    request = create_open_request(client, requester)
    run, items = run_match(client, requester, str(request["id"]))
    candidate = next(item for item in items if item["offer_id"] == offer["id"])
    connection = client.post(
        f"{API}/connections",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "request_id": request["id"],
            "match_run_id": run["id"],
            "candidate_id": candidate["candidate_id"],
            "initial_message": "你好",
        },
    )
    assert connection.status_code == 201, connection.text
    created = db.get(Offer, uuid.UUID(str(offer["id"])))
    assert created is not None
    created.status = "CLOSED"  # keep later matching tests to their own offers
    db.add(created)
    db.commit()
    return requester, recipient, connection.json()


def test_accepting_a_connection_makes_both_people_contacts(
    client: TestClient, db: Session
) -> None:
    requester, recipient, connection = accepted_connection(client, db)
    assert client.get(f"{API}/contacts", headers=requester).json() == []
    for _ in range(2):  # accepting again changes nothing
        accepted = client.post(
            f"{API}/connections/{connection['id']}:accept",
            headers={**recipient, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert accepted.status_code == 200, accepted.text
    mine = client.get(f"{API}/contacts", headers=requester).json()
    theirs = client.get(f"{API}/contacts", headers=recipient).json()
    assert len(mine) == 1 and len(theirs) == 1
    assert mine[0]["id"] == theirs[0]["id"] and mine[0]["status"] == "ACCEPTED"
    assert mine[0]["peer_id"] == str(user_id(client, recipient))
    # The contact opens the conversation the connection already has.
    conversations = client.get(f"{API}/conversations", headers=requester).json()
    assert [item["id"] for item in conversations] == [mine[0]["conversation_id"]]


# 5. archived groups -----------------------------------------------------------


def test_archived_groups_are_not_listed(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    community = create_community(client, headers)
    listed = {
        item["id"] for item in client.get(f"{API}/communities", headers=headers).json()
    }
    assert community["id"] in listed
    row = db.get(Community, uuid.UUID(str(community["id"])))
    assert row is not None
    row.status = "ARCHIVED"
    db.add(row)
    db.commit()
    listed = {
        item["id"] for item in client.get(f"{API}/communities", headers=headers).json()
    }
    assert community["id"] not in listed
    everything = client.get(
        f"{API}/communities", headers=headers, params={"include_archived": True}
    ).json()
    assert community["id"] in {item["id"] for item in everything}


# 6-7. private pages -----------------------------------------------------------


def test_owner_reads_own_posts_and_replies_on_a_private_page(
    client: TestClient, db: Session
) -> None:
    _, owner = new_user(client, db)
    _, viewer = new_user(client, db)
    handle, data = public_page(client, owner)
    post = create_post(client, owner)
    reply = client.post(
        f"{API}/posts/{post['id']}/comments",
        headers=owner,
        json={"client_comment_id": str(uuid.uuid4()), "body": "自己的回复"},
    )
    assert reply.status_code == 201
    data["visibility"] = "PRIVATE"
    assert (
        client.put(
            f"{API}/profiles/me/public", headers={**owner, "If-Match": '"1"'}, json=data
        ).status_code
        == 200
    )
    posts = client.get(f"{API}/profiles/{handle}/posts", headers=owner)
    assert [item["id"] for item in posts.json()] == [post["id"]]
    replies = client.get(f"{API}/profiles/{handle}/replies", headers=owner)
    assert [item["id"] for item in replies.json()] == [reply.json()["id"]]
    assert (
        client.get(f"{API}/profiles/{handle}/posts", headers=viewer).status_code == 404
    )
    assert (
        client.get(f"{API}/profiles/{handle}/replies", headers=viewer).status_code
        == 404
    )


def test_private_page_keeps_discovery_settings_but_hides_them(
    client: TestClient, db: Session
) -> None:
    _, owner = new_user(client, db)
    _, viewer = new_user(client, db)
    flags = {
        "search_visible": True,
        "recommend_visible": True,
        "reply_history_visible": True,
    }
    handle, data = public_page(client, owner, **flags)
    assert (
        len(
            client.get(
                f"{API}/search/people", headers=viewer, params={"q": handle}
            ).json()
        )
        == 1
    )
    data["visibility"] = "PRIVATE"
    hidden = client.put(
        f"{API}/profiles/me/public", headers={**owner, "If-Match": '"1"'}, json=data
    )
    assert hidden.status_code == 200
    assert {key: hidden.json()[key] for key in flags} == flags
    assert (
        client.get(f"{API}/search/people", headers=viewer, params={"q": handle}).json()
        == []
    )
    search = client.get(
        f"{API}/search", headers=viewer, params={"q": handle, "category": "PEOPLE"}
    )
    assert search.status_code == 200 and search.json()["items"] == []
    assert (
        client.get(f"{API}/profiles/{handle}/replies", headers=viewer).status_code
        == 404
    )
    data["visibility"] = "PUBLIC"
    restored = client.put(
        f"{API}/profiles/me/public", headers={**owner, "If-Match": '"2"'}, json=data
    )
    assert {key: restored.json()[key] for key in flags} == flags
    assert (
        len(
            client.get(
                f"{API}/search/people", headers=viewer, params={"q": handle}
            ).json()
        )
        == 1
    )


# 8. run events stop on FAILED_RETRYABLE --------------------------------------


def test_run_events_close_when_the_run_failed_retryable(
    client: TestClient, db: Session
) -> None:
    _, headers = authenticated_user(client, db)
    run = start_run(client, headers, agent_session(client, headers))
    assert run.status_code == 202
    row = db.get(AgentRun, uuid.UUID(run.json()["id"]))
    assert row is not None
    row.status = RunStatus.FAILED_RETRYABLE
    db.add(row)
    db.commit()
    started = time.monotonic()
    events = client.get(f"{API}/agent/runs/{row.id}/events", headers=headers)
    assert events.status_code == 200
    assert time.monotonic() - started < 5  # used to idle for about 60 s


# 9. Chinese details -----------------------------------------------------------


def test_common_errors_have_a_chinese_detail_and_keep_their_code(
    client: TestClient, db: Session
) -> None:
    _, headers = authenticated_user(client, db)
    stale = client.put(
        f"{API}/agent/preferences/me",
        headers={**headers, "If-Match": '"7"'},
        json={"agent_name": "小助手"},
    )
    assert stale.status_code == 412
    assert stale.json()["code"] == "VERSION_CONFLICT"
    assert stale.json()["detail"] == "内容已被修改，请刷新后重试"
    room = client.get(f"{API}/rooms/{uuid.uuid4()}/messages", headers=headers)
    assert room.status_code == 404
    assert room.json()["detail"] != "Room not found"
    assert any("一" <= char <= "鿿" for char in room.json()["detail"])
    connection = client.post(
        f"{API}/connections/{uuid.uuid4()}:accept",
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert connection.status_code == 404
    assert connection.json()["detail"] == "邀请不存在或已失效"


# 10. profile-insight tokens -------------------------------------------------


class CountingGenerator:
    def __init__(self) -> None:
        self.calls = 0
        self.tokens_used = 0

    def generate(self, **_: Any) -> list[Any]:
        self.calls += 1
        self.tokens_used = 1234
        return []


def test_profile_insight_tokens_count_in_the_daily_budgets(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models import User

    user = db.exec(select(User).where(User.is_active)).first()
    assert user is not None
    before = usage_today(db, user.id)[1]
    generator = CountingGenerator()
    maybe_generate_insights(db, user_id=user.id, generator=generator, force=True)
    assert generator.calls == 1
    assert usage_today(db, user.id)[1] == before + 1234
    assert db.exec(
        select(AiTokenUsage).where(
            AiTokenUsage.user_id == user.id, AiTokenUsage.source == "PROFILE_INSIGHT"
        )
    ).first()

    # Over the budget, no generation runs at all.
    monkeypatch.setattr(settings, "AGENT_DAILY_TOKENS_PER_USER", before + 1234)
    maybe_generate_insights(db, user_id=user.id, generator=generator, force=True)
    assert generator.calls == 1
    monkeypatch.setattr(settings, "AGENT_DAILY_TOKENS_PER_USER", 10**12)
    monkeypatch.setattr(settings, "AGENT_DAILY_TOKENS_GLOBAL", 1)
    maybe_generate_insights(db, user_id=user.id, generator=generator, force=True)
    assert generator.calls == 1
    # Clean up so later tests start below every budget.
    for row in db.exec(
        select(AiTokenUsage).where(AiTokenUsage.user_id == user.id)
    ).all():
        db.delete(row)
    db.commit()
    assert Post  # imported for the cursor tests' models
