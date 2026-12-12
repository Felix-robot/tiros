"""会员和组织套餐：兑换码、手动订单、到期回落、额度读取、群套餐、成员导出。"""

import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.quota import check_daily_quota
from app.billing import plans as P
from app.billing.models import Entitlement
from app.billing.service import user_limits
from app.core.config import settings
from app.messaging import tiro_reply
from tests.community.test_communities import authenticated_user
from tests.marketplace.test_marketplace import create_open_request
from tests.messaging.test_messaging import messaging_fixture

API = f"{settings.API_V1_STR}/billing"


def codes(
    client: TestClient, admin: dict[str, str], plan: str, days: int = 31, count: int = 1
) -> list[str]:
    r = client.post(
        f"{API}/admin/codes",
        headers=admin,
        json={"plan": plan, "days": days, "count": count},
    )
    assert r.status_code == 200, r.text
    return r.json()["codes"]


def test_plans_and_free_by_default(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    plans = client.get(f"{API}/plans", headers=headers).json()
    assert {p["sku"] for p in plans["products"]} == set(P.PRODUCTS)
    assert plans["payment_enabled"] is False
    assert plans["plus"]["people_results"] > plans["free"]["people_results"]
    me = client.get(f"{API}/me", headers=headers).json()
    assert (
        me["plan"] == "free" and me["plan_name"] == "免费版" and me["ends_at"] is None
    )


def test_redeem_code_once_and_extend(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    user, headers = authenticated_user(client, db)
    _, other = authenticated_user(client, db)
    assert (
        client.post(
            f"{API}/admin/codes",
            headers=headers,
            json={"plan": "plus", "days": 31, "count": 1},
        ).status_code
        == 403
    )
    first, second = codes(client, superuser_token_headers, "plus", count=2)
    assert len(first) == 6 and len(second) == 6
    r = client.post(f"{API}/redeem", headers=headers, json={"code": first.lower()})
    assert r.status_code == 200, r.text
    assert client.get(f"{API}/me", headers=headers).json()["plan"] == "plus"
    used = client.post(f"{API}/redeem", headers=other, json={"code": first})
    assert used.status_code == 409 and used.json()["code"] == "CODE_USED"
    bad = client.post(f"{API}/redeem", headers=other, json={"code": "AAAA-BBBB-CCCC"})
    assert bad.status_code == 404 and "兑换码" in bad.json()["detail"]
    # 第二张接在第一张后面
    assert (
        client.post(f"{API}/redeem", headers=headers, json={"code": second}).status_code
        == 200
    )
    # 自定义 6 位易记兑换码
    custom_res = client.post(
        f"{API}/admin/codes",
        headers=superuser_token_headers,
        json={"plan": "plus", "days": 30, "custom_codes": ["VIP666"]},
    )
    assert custom_res.status_code == 200 and custom_res.json()["codes"] == ["VIP666"]
    assert (
        client.post(f"{API}/redeem", headers=other, json={"code": "vip666"}).status_code
        == 200
    )
    rows = db.exec(
        select(Entitlement)
        .where(Entitlement.user_id == user.id)
        .order_by(Entitlement.starts_at)
    ).all()
    assert len(rows) == 2 and rows[1].starts_at == rows[0].ends_at


def test_expired_and_revoked_fall_back_to_free(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    user, headers = authenticated_user(client, db)
    r = client.post(
        f"{API}/admin/grants",
        headers=superuser_token_headers,
        json={"plan": "plus", "days": 30, "email": user.email, "note": "内测"},
    )
    assert r.status_code == 200, r.text
    assert (
        user_limits(db, user.id).people_results == P.user_limits(P.PLUS).people_results
    )
    ent = db.get(Entitlement, uuid.UUID(r.json()["id"]))
    assert ent is not None
    ent.starts_at -= timedelta(days=60)
    ent.ends_at -= timedelta(days=60)
    db.add(ent)
    db.commit()
    assert client.get(f"{API}/me", headers=headers).json()["plan"] == "free"
    r = client.post(
        f"{API}/admin/grants",
        headers=superuser_token_headers,
        json={"plan": "plus", "days": 30, "user_id": str(user.id)},
    )
    assert client.get(f"{API}/me", headers=headers).json()["plan"] == "plus"
    client.post(
        f"{API}/admin/entitlements/{r.json()['id']}:revoke",
        headers=superuser_token_headers,
    )
    assert client.get(f"{API}/me", headers=headers).json()["plan"] == "free"
    # 会员开给群不行
    bad = client.post(
        f"{API}/admin/grants",
        headers=superuser_token_headers,
        json={"plan": "club", "days": 30, "user_id": str(user.id)},
    )
    assert bad.status_code == 400


def test_orders_manual_and_unconfigured(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    _, headers = authenticated_user(client, db)
    wx = client.post(f"{API}/orders", headers=headers, json={"sku": "plus_year"})
    assert wx.status_code == 503
    assert wx.json()["code"] == "PAYMENT_NOT_CONFIGURED"
    r = client.post(
        f"{API}/orders",
        headers=headers,
        json={"sku": "plus_year", "provider": "manual", "contact": "wx: abc"},
    )
    assert r.status_code == 201, r.text
    order = r.json()["order"]
    assert order["status"] == "PENDING" and order["amount_fen"] == 19800
    assert client.get(f"{API}/me", headers=headers).json()["plan"] == "free"
    pending = client.get(f"{API}/admin/orders", headers=superuser_token_headers).json()
    assert order["id"] in {o["id"] for o in pending}
    for _ in range(2):  # 重复确认只开通一次
        ok = client.post(
            f"{API}/admin/orders/{order['id']}:confirm", headers=superuser_token_headers
        )
        assert ok.status_code == 200 and ok.json()["status"] == "PAID"
    rows = db.exec(
        select(Entitlement).where(Entitlement.order_id == uuid.UUID(order["id"]))
    ).all()
    assert len(rows) == 1 and (rows[0].ends_at - rows[0].starts_at).days == 366
    assert client.get(f"{API}/me", headers=headers).json()["plan"] == "plus"


def test_daily_quota_reads_plan(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import HTTPException

    from app.agent import quota

    user, _ = authenticated_user(client, db)
    monkeypatch.setattr(settings, "AGENT_DAILY_RUNS_PER_USER", 2)
    monkeypatch.setattr(quota, "usage_today", lambda *_: (5, 0))
    with pytest.raises(HTTPException) as caught:
        check_daily_quota(db, user.id, new_run=True)
    assert "会员" in caught.value.detail["message"]
    client.post(
        f"{API}/admin/grants",
        headers=superuser_token_headers,
        json={"plan": "plus", "days": 1, "user_id": str(user.id)},
    )
    check_daily_quota(db, user.id, new_run=True)  # Plus 有 150 次


def test_open_needs_cap(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, headers = authenticated_user(client, db)
    monkeypatch.setattr(settings, "FREE_OPEN_NEEDS", 1)
    create_open_request(client, headers)
    with pytest.raises(AssertionError):
        create_open_request(client, headers)


def test_community_plan_redeem_export_and_group_replies(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner, member, _, community_id, room_id = messaging_fixture(client, db)
    free = client.get(f"{API}/communities/{community_id}", headers=member).json()
    assert free["plans"] == [] and free["can_manage"] is False
    assert (
        client.get(
            f"{API}/communities/{community_id}/members.csv", headers=owner
        ).status_code
        == 402
    )

    (code,) = codes(client, superuser_token_headers, "club", days=150)
    no_group = client.post(f"{API}/redeem", headers=owner, json={"code": code})
    assert no_group.json()["code"] == "CODE_NEEDS_GROUP"
    not_admin = client.post(
        f"{API}/redeem",
        headers=member,
        json={"code": code, "community_id": community_id},
    )
    assert not_admin.status_code == 403
    ok = client.post(
        f"{API}/redeem",
        headers=owner,
        json={"code": code, "community_id": community_id},
    )
    assert ok.status_code == 200, ok.text
    club = client.get(f"{API}/communities/{community_id}", headers=owner).json()
    assert club["max_members"] == 2000 and "member_export" in club["features"]
    assert club["plans"][0]["plan_name"] == "社团版"
    csv = client.get(f"{API}/communities/{community_id}/members.csv", headers=owner)
    assert csv.status_code == 200 and "群主" in csv.text
    assert (
        client.get(
            f"{API}/communities/{community_id}/members.csv", headers=member
        ).status_code
        == 403
    )

    # 群 @Tiro 回复：免费群按个人次数算，社团版的群不算
    me = client.get(f"{settings.API_V1_STR}/users/me", headers=member).json()
    monkeypatch.setattr(tiro_reply, "group_replies_today", lambda *_: 10**9)
    monkeypatch.setattr(settings, "FREE_GROUP_TIRO_REPLIES_PER_DAY", 20)
    assert (
        tiro_reply.reply_status(
            db, room_id=uuid.UUID(room_id), user_id=uuid.UUID(me["id"])
        )
        == "queued"
    )
    db.exec(
        select(Entitlement).where(Entitlement.community_id == uuid.UUID(community_id))
    ).one()
    for e in db.exec(
        select(Entitlement).where(Entitlement.community_id == uuid.UUID(community_id))
    ).all():
        client.post(
            f"{API}/admin/entitlements/{e.id}:revoke", headers=superuser_token_headers
        )
    db.expire_all()
    assert (
        tiro_reply.reply_status(
            db, room_id=uuid.UUID(room_id), user_id=uuid.UUID(me["id"])
        )
        == "quota_exceeded"
    )
