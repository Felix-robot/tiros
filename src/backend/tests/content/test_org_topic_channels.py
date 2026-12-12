"""频道改版（12-12 CTO）：社群频道只给付费组织开、官方频道按主题自动收录、
发现「综合」按兴趣加权、「仅联系人」和「仅互关」合并成「互相关注可见」。"""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import MemoryItem
from app.content.catalog import ensure_default_channels
from app.content.channel_topics import classify
from app.content.models import Channel, Post
from tests.community.test_org_tools import grant
from tests.content.test_content_api import create_post
from tests.content.test_follows import follow
from tests.marketplace.test_marketplace import new_user
from tests.messaging.test_messaging import messaging_fixture

API = "/api/v1"


def official(db: Session, slug: str) -> str:
    ensure_default_channels(db)
    return str(db.exec(select(Channel).where(Channel.slug == slug)).one().id)


def feed_ids(
    client: TestClient, headers: dict[str, str], **params: object
) -> list[str]:
    r = client.get(f"{API}/feed", headers=headers, params=params)
    assert r.status_code == 200, r.text
    return [item["id"] for item in r.json()]


def test_classify_keywords() -> None:
    assert classify("今晚有人一起打篮球吗") == ["sport"]
    assert classify("用 DeepSeek 做了个小工具，Python 写的")[:2] == [
        "ai",
        "code",
    ] or set(classify("用 DeepSeek 做了个小工具，Python 写的")) == {"ai", "code"}
    assert classify("请查收 email 附件") == []  # 英文整词匹配，email 不算 ai
    assert classify("") == []


def test_org_channel_only_for_paid_org_admins(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    owner, member, outsider, cid, _ = messaging_fixture(client, db)
    name = f"社群{uuid.uuid4().hex[:6]}"
    body = {"community_id": cid, "name": name, "description": "活动和招新"}
    # 免费群：402
    r = client.post(f"{API}/channels", headers=owner, json=body)
    assert r.status_code == 402 and r.json()["code"] == "PLAN_REQUIRED"
    grant(client, superuser_token_headers, owner, cid, "club")
    # 普通成员、外人都不行
    r = client.post(f"{API}/channels", headers=member, json=body)
    assert r.status_code == 403 and r.json()["code"] == "NOT_ADMIN"
    assert (
        client.post(f"{API}/channels", headers=outsider, json=body).status_code == 404
    )
    # 群主开通
    r = client.post(f"{API}/channels", headers=owner, json=body)
    assert r.status_code == 201, r.text
    ch = r.json()
    assert (
        ch["community_id"] == cid and ch["can_manage"] is True and ch["joined"] is True
    )
    assert ch["community_name"]
    # 一个群只能一个
    r = client.post(f"{API}/channels", headers=owner, json={**body, "name": name + "2"})
    assert r.status_code == 409
    state = client.get(f"{API}/communities/{cid}/org", headers=owner).json()
    assert (
        state["channel"]["id"] == ch["id"] and "community_channel" in state["features"]
    )
    # 任何人都能加入；成员看不到管理权限
    r = client.post(f"{API}/channels/{ch['id']}:join", headers=outsider)
    assert r.status_code == 200 and r.json()["can_manage"] is False
    post = create_post(client, outsider, body="招新什么时候开始", channel_id=ch["id"])
    other = create_post(client, outsider, body="第二条", channel_id=ch["id"])
    # 成员不能置顶 / 删帖
    assert (
        client.put(
            f"{API}/channels/{ch['id']}/pin",
            headers=outsider,
            json={"post_id": post["id"]},
        ).status_code
        == 403
    )
    # 管理员置顶：第一页最前面、带 pinned
    r = client.put(
        f"{API}/channels/{ch['id']}/pin", headers=owner, json={"post_id": post["id"]}
    )
    assert r.status_code == 200 and r.json()["pinned_post_id"] == post["id"]
    items = client.get(
        f"{API}/feed", headers=outsider, params={"channel_id": ch["id"]}
    ).json()
    assert [i["id"] for i in items] == [post["id"], other["id"]] and items[0][
        "pinned"
    ] is True
    # 管理员删帖
    assert (
        client.delete(
            f"{API}/channels/{ch['id']}/posts/{other['id']}", headers=owner
        ).status_code
        == 204
    )
    assert client.get(f"{API}/posts/{other['id']}", headers=outsider).status_code == 404
    assert feed_ids(client, outsider, channel_id=ch["id"]) == [post["id"]]


def test_individual_cannot_create_channel(client: TestClient, db: Session) -> None:
    _, me = new_user(client, db)
    r = client.post(
        f"{API}/channels",
        headers=me,
        json={"community_id": str(uuid.uuid4()), "name": "我的频道"},
    )
    assert r.status_code == 404


def test_official_channel_collects_posts_by_topic(
    client: TestClient, db: Session
) -> None:
    sport = official(db, "sport")
    _, a = new_user(client, db)
    _, me = new_user(client, db)
    ball = create_post(client, a, body="周六下午东区篮球场 3v3，缺两个人")
    other = create_post(client, a, body="今天的晚霞很好看")
    ids = feed_ids(client, me, channel_id=sport)
    assert ball["id"] in ids and other["id"] not in ids
    # 仍然看可见范围
    hidden = create_post(client, a, body="一起打羽毛球", visibility="SELF")
    assert hidden["id"] not in feed_ids(client, me, channel_id=sport)


def test_mixed_feed_boosts_interests(client: TestClient, db: Session) -> None:
    sport = official(db, "sport")
    music = official(db, "music")
    me_id, me = new_user(client, db)
    _, a = new_user(client, db)
    ball = create_post(client, a, body="有人周末去踢足球吗")
    fillers = [
        create_post(client, a, body=f"随便说说 {i} {uuid.uuid4().hex[:6]}")
        for i in range(8)
    ]
    base = feed_ids(client, me, limit=9)
    assert base[0] == fillers[-1]["id"] and base.index(ball["id"]) == 8
    # 加入「运动」= 告诉 Tiro 感兴趣：页内往前挪
    client.post(f"{API}/channels/{sport}:join", headers=me)
    r = client.get(f"{API}/feed", headers=me, params={"limit": 9})
    items = r.json()
    ids = [i["id"] for i in items]
    assert sorted(ids) == sorted(base) and ids.index(ball["id"]) < 8
    # 整页同一个 cursor（下一页从这一页最早的一条之后开始，不重复不遗漏）
    assert len({i["cursor"] for i in items}) == 1
    client.post(f"{API}/channels/{sport}:leave", headers=me)
    assert feed_ids(client, me, limit=9) == base
    # Tiro 记忆里的兴趣也算
    me2_id, me2 = new_user(client, db)
    tune = create_post(client, a, body="新专辑循环一整天，吉他太好听")
    for i in range(8):
        create_post(client, a, body=f"再随便说说 {i} {uuid.uuid4().hex[:6]}")
    assert feed_ids(client, me2, limit=9).index(tune["id"]) == 8
    db.add(
        MemoryItem(
            owner_id=me2_id,
            memory_type="INTEREST",
            content={"text": "喜欢弹吉他、听音乐"},
            source_type="USER",
        )
    )
    db.commit()
    assert music and feed_ids(client, me2, limit=9).index(tune["id"]) < 8


def test_contacts_visibility_merged_into_mutual(
    client: TestClient, db: Session
) -> None:
    a_id, a = new_user(client, db)
    b_id, b = new_user(client, db)
    _, c = new_user(client, db)
    post = create_post(client, a, body="互关才能看", visibility="CONTACTS")
    assert post["visibility"] == "MUTUAL"
    assert db.get(Post, uuid.UUID(post["id"])).visibility == "MUTUAL"
    again = client.post(
        f"{API}/posts",
        headers=a,
        json={
            "client_post_id": str(uuid.uuid4()),
            "body": "x",
            "visibility": "CONTACTS",
        },
    )
    assert again.status_code == 201
    follow(client, a, b_id)
    assert client.get(f"{API}/posts/{post['id']}", headers=b).status_code == 404
    follow(client, b, a_id)
    assert client.get(f"{API}/posts/{post['id']}", headers=b).status_code == 200
    assert client.get(f"{API}/posts/{post['id']}", headers=c).status_code == 404
