"""Acceptance tests for 1,000-person community rollout, AI-native card onboarding,
post supply-demand matching, custom @Tiro bot skills, and scoped Open API keys."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.intent import IntentType, infer_intent_decision
from app.agent.models import MemoryProposal
from app.agent.people_finder import find_people, rule_understanding
from app.billing import plans as P
from app.billing import service as billing_service
from app.core.config import settings
from app.messaging.models import CommunityMessage, CommunityRoom
from app.messaging.tiro_reply import generate_tiro_reply
from app.messaging.tiros import search_group_tiros
from tests.community.test_communities import authenticated_user, create_community

API = settings.API_V1_STR


def test_permanent_qr_and_6_char_redeem_code_expands_group_capacity(
    client: TestClient, db: Session
) -> None:
    from app.community.models import Community

    owner, owner_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    cid = uuid.UUID(str(community["id"]))

    first = client.get(f"{API}/communities/{cid}/invite-code", headers=owner_headers)
    assert first.status_code == 200
    body = first.json()
    assert body["max_uses"] >= 1_000_000
    code = body["code"]

    # Artificially cap free group at 1 member (already full with owner)
    comm_row = db.get(Community, cid)
    assert comm_row is not None
    comm_row.max_members = 1
    db.add(comm_row)
    db.commit()

    _, joiner_headers = authenticated_user(client, db)
    full = client.post(
        f"{API}/invite-codes/{code}:join",
        headers={**joiner_headers, "Idempotency-Key": uuid.uuid4().hex},
    )
    assert full.status_code == 409
    assert full.json()["code"] == "COMMUNITY_FULL"

    # Mint a 6-character EVENT redeem code and redeem it for this community:
    # the exact same QR code immediately admits new members up to 3,000!
    (six_code,) = billing_service.generate_codes(
        db,
        plan=P.EVENT,
        days=60,
        count=1,
        created_by=owner.id,
        custom_codes=["YX3000"],
    )
    db.commit()
    assert six_code == "YX3000" and len(six_code) == 6
    redeemed = client.post(
        f"{API}/billing/redeem",
        headers=owner_headers,
        json={"code": "yx3000", "community_id": str(cid)},
    )
    assert redeemed.status_code == 200, redeemed.text

    joined = client.post(
        f"{API}/invite-codes/{code}:join",
        headers={**joiner_headers, "Idempotency-Key": uuid.uuid4().hex},
    )
    assert joined.status_code == 200
    preview = client.get(
        f"{API}/invite-codes/{code}/preview", headers=joiner_headers
    ).json()
    assert preview["max_members"] == 3000


def test_ai_native_profile_proposal_creates_public_page_and_enables_discovery(
    client: TestClient, db: Session
) -> None:
    # 1) Free-form self-intro paragraph routes to PROFILE_UPDATE, not PEOPLE_SEARCH
    intro = "我是做独立开发的，主要擅长小程序开发和React全栈，最近想找懂财务合规的伙伴，我能帮大家评估技术架构"
    assert infer_intent_decision(intro).intent == IntentType.PROFILE_UPDATE
    assert (
        infer_intent_decision("【生成我的名片】我在做机器人硬件，找嵌入式搭档，能提供3D打印").intent
        == IntentType.PROFILE_UPDATE
    )

    # 2) New user has NO PublicProfile yet; approving a PROFILE_PATCH creates it
    #    and makes them discoverable in both 1-on-1 find_people and group @Tiro.
    alice, alice_headers = authenticated_user(client, db)
    alice.full_name = "独立开发小张"
    db.add(alice)
    bob, bob_headers = authenticated_user(client, db)
    db.commit()

    community = create_community(client, bob_headers)
    cid = uuid.UUID(str(community["id"]))
    code = client.get(f"{API}/communities/{cid}/invite-code", headers=bob_headers).json()["code"]
    join_res = client.post(
        f"{API}/invite-codes/{code}:join",
        headers={**alice_headers, "Idempotency-Key": uuid.uuid4().hex},
    )
    assert join_res.status_code == 200
    room_id = uuid.UUID(join_res.json()["room_id"])

    proposal = MemoryProposal(
        owner_id=alice.id,
        proposal_type="PROFILE_PATCH",
        content={
            "headline": "独立开发者 · 小程序与全栈",
            "bio": "擅长微信小程序与全栈开发，正在找财务合伙人",
            "tags": ["小程序开发", "全栈开发"],
            "cards": {
                "doing": {"status": "已有项目", "project": "校园协作工具", "role": "技术负责人"},
                "help_wanted": {"options": ["找合伙人"], "note": "寻找懂财务与合规的伙伴"},
                "can_offer": {"projects": [{"text": "小程序 MVP 开发与架构评估"}]},
            },
        },
        confidence=1,
    )
    db.add(proposal)
    db.commit()
    db.refresh(proposal)

    approve = client.post(
        f"{API}/agent/memory-proposals/{proposal.id}:approve",
        headers=alice_headers,
    )
    assert approve.status_code == 200, approve.text

    my_pub = client.get(f"{API}/profiles/me/public", headers=alice_headers)
    assert my_pub.status_code == 200
    pub_json = my_pub.json()
    assert pub_json is not None
    assert pub_json["display_name"] == "独立开发小张"
    assert pub_json["visibility"] == "PUBLIC"
    assert "小程序开发" in [t["text"] for t in pub_json["tags"]]

    # Bob can now find Alice via 1-on-1 find_people
    found = find_people(
        db,
        user_id=bob.id,
        query="找会做小程序开发的人",
        understanding=rule_understanding("找会做小程序开发的人"),
    )
    assert any(c["user_id"] == str(alice.id) for c in found["candidates"])

    # Bob can also find Alice via @Tiro inside the group room (even matching card/bio text!)
    room = db.get(CommunityRoom, room_id)
    assert room is not None
    room.next_message_seq += 1
    msg = CommunityMessage(
        room_id=room.id,
        community_id=cid,
        sender_id=bob.id,
        seq=room.next_message_seq,
        client_message_id=uuid.uuid4(),
        payload_hash="test",
        content="@Tiro 谁能帮做架构评估",
    )
    db.add(room)
    db.add(msg)
    db.commit()
    group_res = search_group_tiros(db, room_id=room.id, message_id=msg.id, viewer_id=bob.id)
    assert any(c.user_id == alice.id for c in group_res.candidates)


def test_serious_post_extracts_supply_demand_and_matches_in_people_finder(
    client: TestClient, db: Session
) -> None:
    penguin, penguin_headers = authenticated_user(client, db)
    penguin.full_name = "小企鹅"
    db.add(penguin)
    seeker, _ = authenticated_user(client, db)
    db.commit()

    create_res = client.post(
        f"{API}/posts",
        headers=penguin_headers,
        json={
            "client_post_id": str(uuid.uuid4()),
            "body": "我们团队正在做一个高校创业项目，目前诚招一位会微信小程序开发的技术同学，另外还想找一位懂财务记账的伙伴一起合作！",
            "visibility": "PUBLIC",
        },
    )
    assert create_res.status_code == 201, create_res.text
    post_json = create_res.json()
    sd = post_json["supply_demand"]
    assert sd is not None
    assert "小程序开发" in sd["seeking"]
    assert "财务与合规" in sd["seeking"] or any("财务" in s for s in sd["seeking"])

    # Seeker searches for mini-program opportunities: Tiro surfaces Penguin's post
    # even though Penguin never set up a PublicProfile!
    found = find_people(
        db,
        user_id=seeker.id,
        query="找小程序开发合作",
        understanding=rule_understanding("找小程序开发合作"),
    )
    assert any(p["post_id"] == post_json["id"] for p in found["posts"])


def test_custom_bot_skills_ssrf_guard_and_scoped_open_api_keys(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    cid = str(community["id"])

    # 1) SSRF guard blocks localhost / internal addresses on HTTP_API and FEISHU_WEBHOOK
    blocked = client.post(
        f"{API}/communities/{cid}/skills",
        headers=owner_headers,
        json={
            "name": "内网探测",
            "trigger": "探测",
            "skill_type": "HTTP_API",
            "config_json": {"method": "GET", "url": "http://127.0.0.1:8000/api/v1/utils/health-check/"},
        },
    )
    assert blocked.status_code == 422

    # 2) Create a PROMPT custom skill, test it, and trigger it via @Tiro in group chat
    created = client.post(
        f"{API}/communities/{cid}/skills",
        headers=owner_headers,
        json={
            "name": "路演点评官",
            "trigger": "点评",
            "description": "给群友的项目想法做亮点和短板点评",
            "skill_type": "PROMPT",
            "config_json": {"prompt": "一针见血点评群友的项目想法，指出亮点与合作建议。"},
        },
    )
    assert created.status_code == 201, created.text
    skill_id = created.json()["id"]

    tested = client.post(
        f"{API}/communities/{cid}/skills/{skill_id}:test",
        headers=owner_headers,
        json={"input_text": "我想做校园二手书共享柜"},
    )
    assert tested.status_code == 200
    assert "路演点评官" in tested.json()["reply"]

    room = db.exec(
        select(CommunityRoom).where(CommunityRoom.community_id == uuid.UUID(cid))
    ).first()
    assert room is not None
    room.next_message_seq += 1
    ask_msg = CommunityMessage(
        room_id=room.id,
        community_id=uuid.UUID(cid),
        sender_id=owner.id,
        seq=room.next_message_seq,
        client_message_id=uuid.uuid4(),
        payload_hash="skill-ask",
        content="@Tiro 点评 做一个AI社群供需匹配工具",
    )
    db.add(room)
    db.add(ask_msg)
    db.commit()
    reply_msg = generate_tiro_reply(db, request_message_id=ask_msg.id, user_id=owner.id)
    assert reply_msg is not None
    assert reply_msg.kind == "TIROS_REPLY"
    assert (reply_msg.content_json or {}).get("skill_name") == "路演点评官"

    # 3) Scoped Open API Key (read-only vs write) + Feishu challenge endpoint
    key_res = client.post(
        f"{API}/integrations/api-keys",
        headers=owner_headers,
        json={"name": "飞书多维表格只读同步", "scopes": ["read"]},
    )
    assert key_res.status_code == 201, key_res.text
    raw_key = key_res.json()["api_key"]
    assert raw_key.startswith("tiros_sk_")

    export_res = client.get(
        f"{API}/open/communities/{cid}/supply-demand",
        headers={"X-API-Key": raw_key},
    )
    assert export_res.status_code == 200
    assert export_res.json()["community_id"] == cid

    # Read-only key cannot perform POST writes
    write_denied = client.post(
        f"{API}/posts",
        headers={"Authorization": f"Bearer {raw_key}"},
        json={"client_post_id": str(uuid.uuid4()), "body": "测试只读密钥拦截", "visibility": "PUBLIC"},
    )
    assert write_denied.status_code == 403

    # Feishu Event Subscription url_verification handshake
    challenge = client.post(
        f"{API}/open/feishu/events",
        json={"type": "url_verification", "challenge": "feishu_verify_abc123"},
    )
    assert challenge.status_code == 200
    assert challenge.json() == {"challenge": "feishu_verify_abc123"}


def test_feishu_outbound_quick_connect_and_auto_sync(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from typing import Any as _Any

    from app.community import skills_service

    calls: list[tuple[str, str, dict[str, _Any] | None]] = []

    def fake_safe_http(
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, _Any] | None = None,
        timeout: float = 6.0,
    ) -> tuple[int, _Any]:
        _ = headers, timeout
        calls.append((method, url, json_body))
        if "/fields" in url:
            return 200, {
                "code": 0,
                "data": {"items": [{"field_name": "文本", "type": 1}]},
            }
        return 200, {"code": 0, "msg": "ok"}

    monkeypatch.setattr(skills_service, "_safe_http_json", fake_safe_http)
    monkeypatch.setattr(skills_service, "_validate_external_url", lambda _u: None)

    parsed = skills_service.parse_feishu_bitable_url(
        "https://team.feishu.cn/base/BascnCoreTeam123?table=tblSupply99&view=vew01"
    )
    assert parsed == {
        "feishu_host": "https://open.feishu.cn",
        "app_token": "BascnCoreTeam123",
        "table_id": "tblSupply99",
    }

    owner, owner_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    cid = str(community["id"])

    # 1) One-click Feishu Group Webhook quick-connect sends outbound hello ping
    hook_res = client.post(
        f"{API}/communities/{cid}/feishu/webhook",
        headers=owner_headers,
        json={
            "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/testtoken12345",
            "auto_sync_events": True,
            "send_test": True,
        },
    )
    assert hook_res.status_code == 200, hook_res.text
    assert hook_res.json()["tested"] is True
    assert any("/hook/testtoken12345" in u for _, u, _ in calls)

    # 2) One-click Feishu Bitable quick-connect from full browser URL auto-detects
    #    column "文本" and installs BOTH @Tiro 登记 and @Tiro 查库
    bt_res = client.post(
        f"{API}/communities/{cid}/feishu/bitable",
        headers=owner_headers,
        json={
            "bitable_url": "https://team.feishu.cn/base/BascnCoreTeam123?table=tblSupply99",
            "personal_base_token": "pt-secret-base-token",
            "auto_sync_events": True,
        },
    )
    assert bt_res.status_code == 200, bt_res.text
    bt_body = bt_res.json()
    assert bt_body["app_token"] == "BascnCoreTeam123"
    assert bt_body["table_id"] == "tblSupply99"
    assert bt_body["text_field"] == "文本"
    assert {s["trigger"] for s in bt_body["skills"]} == {"登记", "查库"}

    # 3) New member joining + approving an AI supply-demand card automatically
    #    pushes outbound to BOTH Feishu Group Webhook and Feishu Bitable!
    calls.clear()
    member, member_headers = authenticated_user(client, db)
    member.full_name = "核心成员阿泽"
    db.add(member)
    db.commit()

    invite_code = client.get(
        f"{API}/communities/{cid}/invite-code", headers=owner_headers
    ).json()["code"]
    joined = client.post(
        f"{API}/invite-codes/{invite_code}:join",
        headers={**member_headers, "Idempotency-Key": uuid.uuid4().hex},
    )
    assert joined.status_code == 200
    assert any(
        "/hook/" in u and "新成员入群" in str(b) for _, u, b in calls
    ), calls

    calls.clear()
    prop = MemoryProposal(
        owner_id=member.id,
        proposal_type="PROFILE_PATCH",
        content={
            "headline": "AI 产品与增长",
            "tags": ["AI产品", "增长运营"],
            "cards": {
                "doing": {"status": "已有项目", "project": "Tiros 社群", "role": "联合发起"},
                "help_wanted": {"options": ["找合伙人"], "note": "找高校社群主理人"},
                "can_offer": {"projects": [{"text": "飞书自动化与增长策略"}]},
            },
        },
        confidence=1,
    )
    db.add(prop)
    db.commit()
    db.refresh(prop)
    approved = client.post(
        f"{API}/agent/memory-proposals/{prop.id}:approve",
        headers=member_headers,
    )
    assert approved.status_code == 200
    assert any("/hook/" in u and "供需名片更新" in str(b) for _, u, b in calls)
    assert any("/records" in u and "文本" in str(b) for _, u, b in calls)
