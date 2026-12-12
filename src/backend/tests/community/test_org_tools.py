"""社团版 / 赛事版群工具：公告、@所有人、主办方群发、组队卡片、组队统计的权限、套餐开关和次数。"""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from tests.billing.test_billing import codes
from tests.community.test_communities import authenticated_user, current_code, join_code
from tests.messaging.test_messaging import messaging_fixture

V1 = settings.API_V1_STR


def grant(
    client: TestClient,
    admin: dict[str, str],
    owner: dict[str, str],
    cid: str,
    plan: str,
) -> None:
    (code,) = codes(client, admin, plan, days=60)
    r = client.post(
        f"{V1}/billing/redeem", headers=owner, json={"code": code, "community_id": cid}
    )
    assert r.status_code == 200, r.text


def main_room(client: TestClient, headers: dict[str, str], cid: str) -> str:
    """和前端 fetchRoom 一样：最早的 GENERAL 房间（公告、群发都发在这里）。"""
    rooms = client.get(f"{V1}/communities/{cid}/rooms", headers=headers).json()
    live = sorted(
        (r for r in rooms if r["status"] == "ACTIVE"), key=lambda r: r["created_at"]
    )
    return next((r["id"] for r in live if r["room_type"] == "GENERAL"), live[0]["id"])


def say(client: TestClient, headers: dict[str, str], room_id: str, text: str):  # noqa: ANN201
    return client.post(
        f"{V1}/rooms/{room_id}/messages",
        headers=headers,
        json={"client_message_id": str(uuid.uuid4()), "content": text},
    )


def test_at_all_free_owner_once_a_day_paid_admins_only(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    owner, member, _, cid, room = messaging_fixture(client, db)
    # 免费群：成员不能，群主每天 1 次
    r = say(client, member, room, "@所有人 开会")
    assert r.status_code == 403 and r.json()["code"] == "AT_ALL_FORBIDDEN"
    state = client.get(f"{V1}/communities/{cid}/org", headers=owner).json()
    assert state["can_at_all"] is True and state["at_all_left"] == 1
    assert say(client, owner, room, "@所有人 开会").status_code == 201
    r = say(client, owner, room, "@所有人 再说一次")
    assert r.status_code == 429 and r.json()["code"] == "AT_ALL_LIMIT"
    assert (
        client.get(f"{V1}/communities/{cid}/org", headers=owner).json()["can_at_all"]
        is False
    )
    # 普通消息不受影响
    assert say(client, member, room, "收到").status_code == 201
    # 社团版：群主不限次数，普通成员仍不能
    grant(client, superuser_token_headers, owner, cid, "club")
    assert say(client, owner, room, "@所有人 第三次").status_code == 201
    assert say(client, member, room, "@所有人 我也想").status_code == 403
    state = client.get(f"{V1}/communities/{cid}/org", headers=owner).json()
    assert state["can_at_all"] is True and state["at_all_left"] is None


def test_announcement_gated_admin_only_and_posts_notice(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    owner, member, outsider, cid, _ = messaging_fixture(client, db)
    url = f"{V1}/communities/{cid}/announcement"
    r = client.put(url, headers=owner, json={"text": "周六 9 点集合"})
    assert (
        r.status_code == 402
        and r.json()["code"] == "PLAN_REQUIRED"
        and "社团版" in r.json()["detail"]
    )
    grant(client, superuser_token_headers, owner, cid, "club")
    assert client.put(url, headers=member, json={"text": "我改的"}).status_code == 403
    assert (
        client.get(f"{V1}/communities/{cid}/org", headers=outsider).status_code == 404
    )
    assert client.put(url, headers=owner, json={"text": "长" * 501}).status_code == 400
    r = client.put(url, headers=owner, json={"text": "周六 9 点集合"})
    assert r.status_code == 200 and r.json()["text"] == "周六 9 点集合"
    st = client.get(f"{V1}/communities/{cid}/org", headers=member).json()
    assert st["announcement"]["text"] == "周六 9 点集合" and st["is_admin"] is False
    msgs = client.get(
        f"{V1}/rooms/{main_room(client, member, cid)}/messages", headers=member
    ).json()["items"]
    notes = [m for m in msgs if m["kind"] == "GROUP_NOTICE"]
    assert len(notes) == 1 and notes[0]["content"].startswith("[群公告]")
    # 同样的内容不再发一次；改了再发；清空不发
    client.put(url, headers=owner, json={"text": "周六 9 点集合"})
    client.put(url, headers=owner, json={"text": "改到 10 点"})
    r = client.put(url, headers=owner, json={"text": ""})
    assert r.status_code == 200 and r.json() is None
    assert (
        client.get(f"{V1}/communities/{cid}/org", headers=member).json()["announcement"]
        is None
    )
    msgs = client.get(
        f"{V1}/rooms/{main_room(client, member, cid)}/messages", headers=member
    ).json()["items"]
    assert sum(m["kind"] == "GROUP_NOTICE" for m in msgs) == 2


def test_broadcast_event_only_three_a_day(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    owner, member, _, cid, _ = messaging_fixture(client, db)
    url = f"{V1}/communities/{cid}/broadcasts"
    body = {"title": "报名截止", "text": "周五 18 点前交队伍名单", "remind": True}
    assert client.post(url, headers=owner, json=body).status_code == 402
    grant(client, superuser_token_headers, owner, cid, "club")
    assert client.post(url, headers=owner, json=body).status_code == 402  # 社团版没有
    grant(client, superuser_token_headers, owner, cid, "event")
    assert client.post(url, headers=member, json=body).status_code == 403
    for left in (2, 1, 0):
        r = client.post(url, headers=owner, json=body)
        assert r.status_code == 201, r.text
        assert r.json()["left"] == left
    r = client.post(url, headers=owner, json=body)
    assert r.status_code == 429 and r.json()["code"] == "BROADCAST_LIMIT"
    msgs = client.get(
        f"{V1}/rooms/{main_room(client, member, cid)}/messages", headers=member
    ).json()["items"]
    b = [m for m in msgs if m["content_json"].get("notice") == "broadcast"]
    assert len(b) == 3 and b[0]["content"].startswith("@所有人 [主办方通知] 报名截止")
    # 群发不占 @所有人 的次数
    assert (
        client.get(f"{V1}/communities/{cid}/org", headers=owner).json()["can_at_all"]
        is True
    )
    assert (
        client.get(f"{V1}/communities/{cid}/org", headers=owner).json()[
            "broadcasts_left"
        ]
        == 0
    )


def test_team_cards_apply_full_and_stats(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    owner, member, _, cid, _ = messaging_fixture(client, db)
    _, third = authenticated_user(client, db)
    code = current_code(client, owner, cid)
    assert (
        join_code(client, third, str(code["token"]), key="team-third").status_code
        == 200
    )
    card = {
        "skills": "前端",
        "looking_for": "会做设计的",
        "roles": ["设计", "后端", "设计"],
        "team_size": 4,
        "have_count": 2,
    }
    mine = f"{V1}/communities/{cid}/team-cards/me"
    assert client.put(mine, headers=member, json=card).status_code == 402
    assert (
        client.get(f"{V1}/communities/{cid}/team-stats", headers=owner).status_code
        == 402
    )
    grant(client, superuser_token_headers, owner, cid, "event")
    r = client.put(mine, headers=member, json=card)
    assert (
        r.status_code == 200
        and r.json()["roles"] == ["设计", "后端"]
        and r.json()["status"] == "OPEN"
    )
    card_id = r.json()["id"]
    bad = client.put(mine, headers=third, json={**card, "have_count": 5})
    assert bad.status_code == 400
    # 筛选
    assert (
        len(
            client.get(
                f"{V1}/communities/{cid}/team-cards?role=设计", headers=third
            ).json()
        )
        == 1
    )
    assert (
        client.get(f"{V1}/communities/{cid}/team-cards?role=产品", headers=third).json()
        == []
    )
    # 申请：替申请人关注对方并私聊；自己不能申请自己
    assert (
        client.post(
            f"{V1}/team-cards/{card_id}:apply", headers=member, json={}
        ).status_code
        == 400
    )
    r = client.post(
        f"{V1}/team-cards/{card_id}:apply", headers=third, json={"note": "我会 Figma"}
    )
    assert (
        r.status_code == 200
        and r.json()["via"] in {"dm", "recorded"}
        and r.json()["card"]["applied"]
    )
    seen = client.get(f"{V1}/communities/{cid}/team-cards", headers=member).json()[0]
    assert (
        seen["mine"] and seen["applicant_count"] == 1 and len(seen["applicants"]) == 1
    )
    other_view = client.get(f"{V1}/communities/{cid}/team-cards", headers=third).json()[
        0
    ]
    assert other_view["applicants"] == []
    # 统计：发卡人和申请人算找队中，群主未表态
    st = client.get(f"{V1}/communities/{cid}/team-stats", headers=owner).json()
    assert (
        st["total"],
        st["seeking"],
        st["teamed"],
        st["silent"],
        st["card_count"],
    ) == (3, 2, 0, 1, 1)
    assert (
        client.get(f"{V1}/communities/{cid}/team-stats", headers=member).status_code
        == 403
    )
    # 已满：别人不能再申请，只有发卡人能改
    assert (
        client.post(f"{V1}/team-cards/{card_id}:full", headers=third).status_code == 403
    )
    r = client.post(f"{V1}/team-cards/{card_id}:full", headers=member)
    assert r.json()["status"] == "FULL" and r.json()["have_count"] == 4
    assert (
        client.post(
            f"{V1}/team-cards/{card_id}:apply", headers=third, json={}
        ).status_code
        == 409
    )
    st = client.get(f"{V1}/communities/{cid}/team-stats", headers=owner).json()
    assert (st["teamed"], st["seeking"], st["silent"]) == (1, 0, 2)
    csv = client.get(f"{V1}/communities/{cid}/team-stats.csv", headers=owner)
    assert csv.status_code == 200 and "已组队" in csv.text
    # 管理员能删别人的卡片
    assert client.delete(f"{V1}/team-cards/{card_id}", headers=third).status_code == 403
    assert client.delete(f"{V1}/team-cards/{card_id}", headers=owner).status_code == 204
