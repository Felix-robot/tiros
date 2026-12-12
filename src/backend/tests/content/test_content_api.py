import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, col, select

from app.agent.models import DemandRequest, Offer, UserBlock
from app.content.catalog import DEFAULT_CHANNELS, ensure_default_channels
from app.content.models import Channel
from tests.marketplace.test_marketplace import (
    create_offer,
    create_open_request,
    new_user,
    run_match,
)


def user_id(client: TestClient, headers: dict[str, str]) -> uuid.UUID:
    response = client.get("/api/v1/users/me", headers=headers)
    assert response.status_code == 200
    return uuid.UUID(response.json()["id"])


def create_post(client: TestClient, headers: dict[str, str], **overrides: object) -> dict[str, object]:
    body: dict[str, object] = {
        "client_post_id": str(uuid.uuid4()),
        "body": "寻找前端伙伴 #AI",
        "visibility": "PUBLIC",
    }
    body.update(overrides)
    response = client.post("/api/v1/posts", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()  # type: ignore[no-any-return]


def test_default_channels_are_real_and_initialization_preserves_edits(db: Session) -> None:
    db.add(Channel(slug="campus-life", name="校园生活", category="GENERAL",
                   description="校园活动、搭子与日常交流"))
    db.commit()
    ensure_default_channels(db)
    channels = {item.slug: item for item in db.exec(select(Channel).where(col(Channel.community_id).is_(None))).all()}
    assert set(channels) == {item[0] for item in DEFAULT_CHANNELS}
    assert channels["campus-life"].category == "生活"
    channels["ai"].description = "社群管理员更新后的介绍"
    db.add(channels["ai"])
    db.commit()
    ensure_default_channels(db)
    repeated = db.exec(select(Channel)).all()
    assert len(repeated) == len(DEFAULT_CHANNELS)
    assert next(item for item in repeated if item.slug == "ai").description == "社群管理员更新后的介绍"


def test_channel_membership_and_post_idempotency(
    client: TestClient, db: Session, normal_user_token_headers: dict[str, str]
) -> None:
    channel = Channel(slug=f"test-{uuid.uuid4().hex}", name="AI Builders")
    db.add(channel)
    db.commit()
    route = f"/api/v1/channels/{channel.id}"
    key = str(uuid.uuid4())
    payload = {"client_post_id": key, "body": "频道内容", "channel_id": str(channel.id)}
    denied = client.post("/api/v1/posts", headers=normal_user_token_headers, json=payload)
    assert denied.status_code == 403
    assert client.post(route + ":join", headers=normal_user_token_headers).json()["member_count"] == 1
    assert client.post(route + ":join", headers=normal_user_token_headers).json()["member_count"] == 1
    assert next(item for item in client.get("/api/v1/channels", headers=normal_user_token_headers).json()
                if item["id"] == str(channel.id))["member_count"] == 1
    created = client.post("/api/v1/posts", headers=normal_user_token_headers, json=payload)
    assert created.status_code == 201
    repeated = client.post("/api/v1/posts", headers=normal_user_token_headers, json=payload)
    assert repeated.json()["id"] == created.json()["id"]
    assert client.post("/api/v1/posts", headers=normal_user_token_headers,
                       json={**payload, "body": "改变内容"}).status_code == 409
    assert client.post(route + ":leave", headers=normal_user_token_headers).json()["member_count"] == 0


def test_contacts_visibility_block_and_cursor(
    client: TestClient, db: Session, normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    owner = user_id(client, normal_user_token_headers)
    outsider = user_id(client, superuser_token_headers)
    public = create_post(client, normal_user_token_headers, body="公开内容")
    private = create_post(client, normal_user_token_headers, body="联系人内容", visibility="CONTACTS")
    private_id = str(private["id"])
    assert client.get(f"/api/v1/posts/{private_id}", headers=superuser_token_headers).status_code == 404
    feed = client.get("/api/v1/feed", headers=superuser_token_headers).json()
    assert public["id"] in {post["id"] for post in feed}
    assert private["id"] not in {post["id"] for post in feed}
    assert client.get("/api/v1/feed", headers=superuser_token_headers,
                      params={"cursor": private_id}).status_code == 404
    block = UserBlock(blocker_id=outsider, blocked_id=owner)
    db.add(block)
    db.commit()
    try:
        assert client.get(f"/api/v1/posts/{public['id']}", headers=superuser_token_headers).status_code == 404
        assert public["id"] not in {post["id"] for post in client.get(
            "/api/v1/feed", headers=superuser_token_headers).json()}
    finally:
        db.delete(block)
        db.commit()


def test_comment_depth_and_post_soft_delete(
    client: TestClient, normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    post = create_post(client, normal_user_token_headers)
    post_id = str(post["id"])
    route = f"/api/v1/posts/{post_id}"
    first = client.post(route + "/comments", headers=normal_user_token_headers,
                        json={"client_comment_id": str(uuid.uuid4()), "body": "第一层"})
    assert first.status_code == 201
    child = client.post(route + "/comments", headers=normal_user_token_headers,
                        json={"client_comment_id": str(uuid.uuid4()), "body": "回复",
                              "parent_id": first.json()["id"]})
    assert child.status_code == 201
    assert client.post(route + "/comments", headers=normal_user_token_headers,
                       json={"client_comment_id": str(uuid.uuid4()), "body": "过深",
                             "parent_id": child.json()["id"]}).status_code == 400
    assert len(client.get(route + "/comments", headers=normal_user_token_headers).json()) == 2
    assert client.delete(route, headers=superuser_token_headers | {"If-Match": '"1"'}).status_code == 404
    assert client.delete(route, headers=normal_user_token_headers).status_code == 428
    assert client.delete(route, headers=normal_user_token_headers | {"If-Match": '"2"'}).status_code == 412
    assert client.delete(route, headers=normal_user_token_headers | {"If-Match": '"1"'}).status_code == 204
    assert client.get(route, headers=normal_user_token_headers).status_code == 404
    assert client.get(route + "/comments", headers=normal_user_token_headers).status_code == 404


def test_like_and_bookmark_idempotent(
    client: TestClient, normal_user_token_headers: dict[str, str]
) -> None:
    post = create_post(client, normal_user_token_headers)
    route = f"/api/v1/posts/{post['id']}"
    for action in ("like", "like", "bookmark", "bookmark"):
        assert client.post(route + f":{action}", headers=normal_user_token_headers).status_code == 204
    updated = client.get(route, headers=normal_user_token_headers).json()
    assert updated["like_count"] == 1 and updated["liked"]
    assert updated["bookmarked"]
    for action in ("unlike", "unlike", "unbookmark", "unbookmark"):
        assert client.post(route + f":{action}", headers=normal_user_token_headers).status_code == 204
    updated = client.get(route, headers=normal_user_token_headers).json()
    assert updated["like_count"] == 0 and not updated["liked"] and not updated["bookmarked"]


def test_comment_reactions_follow_visibility_and_are_idempotent(
    client: TestClient, db: Session,
    normal_user_token_headers: dict[str, str], superuser_token_headers: dict[str, str],
) -> None:
    post = create_post(client, normal_user_token_headers)
    post_route = f"/api/v1/posts/{post['id']}"
    created = client.post(post_route + "/comments", headers=normal_user_token_headers,
                          json={"client_comment_id": str(uuid.uuid4()), "body": "值得关注"})
    assert created.status_code == 201
    comment_id = created.json()["id"]
    route = f"/api/v1/comments/{comment_id}"
    assert created.json()["like_count"] == 0 and not created.json()["liked"]
    for _ in range(2):
        assert client.post(route + ":like", headers=superuser_token_headers).status_code == 204
    viewer_comments = client.get(post_route + "/comments", headers=superuser_token_headers).json()
    owner_comments = client.get(post_route + "/comments", headers=normal_user_token_headers).json()
    assert viewer_comments[0]["like_count"] == 1 and viewer_comments[0]["liked"]
    assert owner_comments[0]["like_count"] == 1 and not owner_comments[0]["liked"]
    for _ in range(2):
        assert client.post(route + ":unlike", headers=superuser_token_headers).status_code == 204
    assert client.get(post_route + "/comments", headers=superuser_token_headers).json()[0]["like_count"] == 0
    block = UserBlock(blocker_id=user_id(client, normal_user_token_headers),
                      blocked_id=user_id(client, superuser_token_headers))
    db.add(block)
    db.commit()
    try:
        assert client.post(route + ":like", headers=superuser_token_headers).status_code == 404
    finally:
        db.delete(block)
        db.commit()
    assert client.delete(post_route, headers=normal_user_token_headers | {"If-Match": '"1"'}).status_code == 204
    assert client.post(route + ":like", headers=superuser_token_headers).status_code == 404


def test_comment_cursor_paginates_only_visible_comments(
    client: TestClient, db: Session,
    normal_user_token_headers: dict[str, str], superuser_token_headers: dict[str, str],
) -> None:
    post = create_post(client, normal_user_token_headers)
    route = f"/api/v1/posts/{post['id']}/comments"
    for index in range(5):
        response = client.post(route, headers=normal_user_token_headers,
                               json={"client_comment_id": str(uuid.uuid4()), "body": f"评论 {index}"})
        assert response.status_code == 201
    first = client.get(route, headers=normal_user_token_headers, params={"limit": 2})
    assert first.status_code == 200 and len(first.json()) == 2
    second = client.get(route, headers=normal_user_token_headers,
                        params={"limit": 2, "cursor": first.json()[-1]["id"]})
    third = client.get(route, headers=normal_user_token_headers,
                       params={"limit": 2, "cursor": second.json()[-1]["id"]})
    assert len(second.json()) == 2 and len(third.json()) == 1
    assert len({item["id"] for page in (first, second, third) for item in page.json()}) == 5
    other_post = create_post(client, normal_user_token_headers)
    assert client.get(f"/api/v1/posts/{other_post['id']}/comments", headers=normal_user_token_headers,
                      params={"cursor": first.json()[-1]["id"]}).status_code == 404
    hidden = client.post(route, headers=superuser_token_headers,
                         json={"client_comment_id": str(uuid.uuid4()), "body": "待屏蔽"})
    assert hidden.status_code == 201
    block = UserBlock(blocker_id=user_id(client, normal_user_token_headers),
                      blocked_id=user_id(client, superuser_token_headers))
    db.add(block)
    db.commit()
    try:
        assert client.get(route, headers=normal_user_token_headers,
                          params={"cursor": hidden.json()["id"]}).status_code == 404
        assert hidden.json()["id"] not in {item["id"] for item in client.get(
            route, headers=normal_user_token_headers).json()}
    finally:
        db.delete(block)
        db.commit()


def test_accepted_connection_grants_contacts_visibility_until_blocked(
    client: TestClient, db: Session,
) -> None:
    _, requester = new_user(client, db)
    _, recipient = new_user(client, db)
    _, outsider = new_user(client, db)
    offer = create_offer(client, recipient, title="Content visibility candidate")
    request = create_open_request(client, requester)
    run, items = run_match(client, requester, str(request["id"]))
    candidate = next(item for item in items if item["offer_id"] == offer["id"])
    connection = client.post(
        "/api/v1/connections",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={"request_id": request["id"], "match_run_id": run["id"],
              "candidate_id": candidate["candidate_id"], "initial_message": "你好"},
    )
    assert connection.status_code == 201
    post = create_post(client, recipient, visibility="CONTACTS")
    route = f"/api/v1/posts/{post['id']}"
    assert client.get(route, headers=requester).status_code == 404
    accepted = client.post(
        f"/api/v1/connections/{connection.json()['id']}:accept",
        headers={**recipient, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert accepted.status_code == 200
    assert client.get(route, headers=requester).status_code == 200
    assert client.get(route, headers=outsider).status_code == 404
    block = UserBlock(blocker_id=user_id(client, requester), blocked_id=user_id(client, recipient))
    db.add(block)
    db.commit()
    try:
        assert client.get(route, headers=requester).status_code == 404
    finally:
        db.delete(block)
        db.commit()
    created_offer = db.get(Offer, uuid.UUID(str(offer["id"])))
    assert created_offer is not None
    created_offer.status = "CLOSED"
    db.add(created_offer)
    created_request = db.get(DemandRequest, uuid.UUID(str(request["id"])))
    assert created_request is not None
    created_request.status = "CANCELLED"
    db.add(created_request)
    db.commit()


def test_topic_feed_keeps_visibility_filter_before_pagination(
    client: TestClient, db: Session, normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    public = create_post(client, normal_user_token_headers, body="找前端 #AI #ai")
    contacts = create_post(client, normal_user_token_headers,
                           body="联系人讨论 #AI", visibility="CONTACTS")
    assert public["topics"] == ["ai"]
    owner_feed = client.get("/api/v1/topics/AI/posts", headers=normal_user_token_headers).json()
    assert {post["id"] for post in owner_feed} >= {public["id"], contacts["id"]}
    outsider_feed = client.get("/api/v1/topics/ai/posts", headers=superuser_token_headers,
                              params={"limit": 1}).json()
    assert [post["id"] for post in outsider_feed] == [public["id"]]
    assert client.get("/api/v1/topics/ai/posts", headers=superuser_token_headers,
                      params={"cursor": contacts["id"]}).status_code == 404
    block = UserBlock(blocker_id=user_id(client, superuser_token_headers),
                      blocked_id=user_id(client, normal_user_token_headers))
    db.add(block)
    db.commit()
    try:
        assert client.get("/api/v1/topics/ai/posts", headers=superuser_token_headers).json() == []
    finally:
        db.delete(block)
        db.commit()


def _count_and_list(client: TestClient, headers: dict[str, str], post_id: str) -> tuple[int, int, list[dict]]:
    """comment_count on the post page and on the feed row, and the comment list the post page draws"""
    one = client.get(f"/api/v1/posts/{post_id}", headers=headers).json()["comment_count"]
    row = next(p for p in client.get("/api/v1/feed", headers=headers, params={"limit": 50}).json()
               if p["id"] == post_id)["comment_count"]
    return one, row, client.get(f"/api/v1/posts/{post_id}/comments", headers=headers).json()


def test_comment_count_matches_what_the_post_page_shows(
    client: TestClient, db: Session,
    normal_user_token_headers: dict[str, str], superuser_token_headers: dict[str, str],
) -> None:
    """12-12 CTO: 「外面显示两条，进去只有一条」. The number on the feed row and on the post page is the
    number of comments the page draws (not deleted), through deletes, moderation and blocks."""
    from app.content.models import Comment

    me, other = normal_user_token_headers, superuser_token_headers
    post = create_post(client, me)
    route = f"/api/v1/posts/{post['id']}/comments"

    def say(headers: dict[str, str], body: str, parent: str | None = None) -> str:
        r = client.post(route, headers=headers, json={"client_comment_id": str(uuid.uuid4()), "body": body,
                                                      "parent_id": parent})
        assert r.status_code == 201, r.text
        return str(r.json()["id"])

    def check(expected: int) -> None:
        one, row, listed = _count_and_list(client, me, str(post["id"]))
        shown = [c for c in listed if not c["deleted"]]
        tops = {c["id"] for c in listed if c["parent_id"] is None}
        # every listed reply hangs under a listed top comment (the page only draws those)
        assert all(c["parent_id"] in tops for c in listed if c["parent_id"]), listed
        assert one == row == len(shown) == expected, (one, row, len(shown), expected)

    a = say(other, "楼主好")
    say(me, "谢谢", a)
    b = say(me, "补充一句")
    say(other, "收到", b)
    check(4)
    # a top comment deleted with a reply under it: 「该评论已删除」 is listed, not counted
    assert client.delete(f"/api/v1/comments/{b}", headers=me).status_code == 204
    check(3)
    # moderation hides a top comment: its replies go with it, in the list and in the count
    hidden = db.get(Comment, uuid.UUID(a))
    assert hidden is not None
    hidden.status = "HIDDEN"
    db.add(hidden)
    db.commit()
    check(1)
    # blocking the other person hides their comments and replies under their threads
    c = say(other, "再来一条")
    say(me, "好的", c)
    check(3)
    block = UserBlock(blocker_id=user_id(client, me), blocked_id=user_id(client, other))
    db.add(block)
    db.commit()
    try:
        check(0)
    finally:
        db.delete(block)
        db.commit()


def test_comment_list_and_feed_use_a_fixed_number_of_queries(
    client: TestClient, normal_user_token_headers: dict[str, str], superuser_token_headers: dict[str, str],
) -> None:
    """opening a post's comments was five queries per comment (272 for one busy post); now a page costs the
    same whatever its length"""
    from sqlalchemy import event

    from app.core.db import engine

    post = create_post(client, normal_user_token_headers)
    route = f"/api/v1/posts/{post['id']}/comments"
    n = [0]

    def count(*_: object, **__: object) -> None:
        n[0] += 1

    def queries(path: str) -> int:
        n[0] = 0
        event.listen(engine, "before_cursor_execute", count)
        try:
            assert client.get(path, headers=normal_user_token_headers).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return n[0]

    def add(k: int) -> None:
        for i in range(k):
            who = superuser_token_headers if i % 2 else normal_user_token_headers
            client.post(route, headers=who, json={"client_comment_id": str(uuid.uuid4()), "body": f"第 {i} 条"})

    add(3)
    few = queries(route)
    add(17)
    assert queries(route) == few <= 15
    feed_few = queries("/api/v1/feed?limit=3")
    assert queries("/api/v1/feed?limit=30") == feed_few <= 20
