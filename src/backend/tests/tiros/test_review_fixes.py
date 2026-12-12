"""Fixes from the 12-10 pre-handover review (spec audit + code review)."""

import socket
import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import AgentRun, AgentSession, utc_now
from app.agent.service import AgentService
from app.community.models import CommunityInvite
from app.core.config import settings
from app.models import Profile
from app.persona.insights import GeneratedInsight, apply_generated
from app.persona.models import ProfileInsight
from app.persona.service import apply_profile_proposal
from app.research import fetch as fetch_module
from app.research.models import WebSearchUsage
from tests.community.test_communities import authenticated_user, create_community
from tests.tiros.test_invite_codes import code_of, join
from tests.tiros.test_research import ask, last_reply, usage

API = settings.API_V1_STR


@pytest.fixture(autouse=True)
def fake_search(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "WEB_SEARCH_PROVIDER", "fake")


def test_fetch_prefers_ipv4(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_getaddrinfo(*_: Any, **__: Any) -> list[Any]:
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("240e:ff:e020::1", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("39.156.66.10", 443)),
        ]

    monkeypatch.setattr(fetch_module.socket, "getaddrinfo", fake_getaddrinfo)
    *_, ip = fetch_module.resolve_public_address("https://www.example.cn/a")
    assert ip == "39.156.66.10"


def test_suggested_tags_are_added_not_replacing() -> None:
    profile = Profile(owner_id=uuid.uuid4(), tags=["机器人", "Python"])
    profile.featured_tags = ["机器人"]
    apply_profile_proposal(profile, {"tags": ["python", "创业"]})
    assert profile.tags == ["机器人", "Python", "创业"]
    assert profile.featured_tags == ["机器人"]

    full = Profile(owner_id=uuid.uuid4(), tags=[f"t{i}" for i in range(9)])
    apply_profile_proposal(full, {"tags": ["新一", "新二"]})
    assert full.tags == [f"t{i}" for i in range(9)] + ["新一"]


def test_empty_round_keeps_pending_insights(client: TestClient, db: Session) -> None:
    user, _ = authenticated_user(client, db)
    pending = ProfileInsight(
        owner_id=user.id,
        category="INTEREST",
        text="对开源硬件感兴趣",
        status="PENDING",
        visibility="PRIVATE",
    )
    db.add(pending)
    db.commit()
    created = apply_generated(
        db, user_id=user.id, generated=[], existing=[pending], exclusions=[]
    )
    db.commit()
    assert created == []
    assert db.get(ProfileInsight, pending.id) is not None

    created = apply_generated(
        db,
        user_id=user.id,
        generated=[GeneratedInsight("SKILL", "会做嵌入式开发", [])],
        existing=[pending],
        exclusions=[],
    )
    db.commit()
    db.expire_all()
    assert [item.text for item in created] == ["会做嵌入式开发"]
    assert db.get(ProfileInsight, pending.id) is None


def test_member_with_expired_code_is_told_already_in(
    client: TestClient, db: Session
) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    code = code_of(client, owner_headers, community_id)["code"]
    _, member_headers = authenticated_user(client, db)
    assert join(client, member_headers, code).status_code == 200

    fresh = client.get(f"{API}/invite-codes/{code}/preview", headers=member_headers)
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["already_member"] is True

    invite = db.exec(select(CommunityInvite).where(CommunityInvite.code == code)).one()
    invite.expires_at = utc_now() - timedelta(minutes=1)
    db.add(invite)
    db.commit()

    preview = client.get(f"{API}/invite-codes/{code}/preview", headers=member_headers)
    assert preview.status_code == 200, preview.text
    assert preview.json()["already_member"] is True
    again = join(client, member_headers, code)
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "ALREADY_MEMBER"

    # group codes are permanent (3f9ddf2): an old expiry date doesn't lock anyone out
    _, stranger_headers = authenticated_user(client, db)
    assert (
        client.get(
            f"{API}/invite-codes/{code}/preview", headers=stranger_headers
        ).status_code
        == 200
    )
    assert join(client, stranger_headers, code).status_code == 200


def test_stalled_run_is_closed_and_slot_freed(client: TestClient, db: Session) -> None:
    user, _ = authenticated_user(client, db)
    session = AgentSession(owner_id=user.id, title="检索")
    db.add(session)
    db.flush()
    run = AgentRun(
        session_id=session.id,
        user_id=user.id,
        status="TOOL_EXECUTING",
        deadline_at=utc_now() - timedelta(minutes=30),
        checkpoint={"research": {"status": "running", "question": "创业补贴"}},
    )
    fresh = AgentRun(
        session_id=session.id,
        user_id=user.id,
        status="TOOL_EXECUTING",
        deadline_at=utc_now() + timedelta(minutes=2),
    )
    db.add(run)
    db.add(fresh)
    db.flush()
    db.add(
        WebSearchUsage(
            user_id=user.id, usage_day="2026-12-10", run_id=run.id, status="reserved"
        )
    )
    db.commit()

    assert AgentService(db).fail_stalled_runs() == 1
    db.expire_all()
    assert db.get(AgentRun, run.id).status == "FAILED_FINAL"  # type: ignore[union-attr]
    assert db.get(AgentRun, fresh.id).status == "TOOL_EXECUTING"  # type: ignore[union-attr]
    assert usage(db, user) == 0
    card = last_reply(db, str(session.id)).content_json
    assert card is not None and card["status"] == "failed"


def test_broken_member_recommendation_keeps_the_search(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent import service as agent_service

    def boom(*_: Any, **__: Any) -> Any:
        raise RuntimeError("bad projection row")

    monkeypatch.setattr(agent_service, "recommend_members", boom)
    user, headers = authenticated_user(client, db)
    session_id, _ = ask(client, headers, "帮我查一下创业补贴")
    card = last_reply(db, session_id).content_json
    assert card is not None and card["status"] in {"completed", "partial"}
    assert usage(db, user) == 1


def test_recommendation_respects_privacy_switches(
    client: TestClient, db: Session
) -> None:
    from app.community.models import Community, CommunityProfileProjection

    _, headers = authenticated_user(client, db)
    community_id = str(create_community(client, headers)["id"])
    code = code_of(client, headers, community_id)["code"]
    member, member_headers = authenticated_user(client, db)
    assert join(client, member_headers, code).status_code == 200
    db.add(
        CommunityProfileProjection(
            community_id=uuid.UUID(community_id),
            user_id=member.id,
            status="PUBLISHED",
            headline="做过校园创业小程序",
            bio="负责过校园二手交易小程序的增长",
            shared_fields=["headline", "bio"],
        )
    )
    db.commit()
    question = "帮我梳理校园创业小程序和竞品"

    session_id, _ = ask(client, headers, question)
    assert last_reply(db, session_id).content_json["recommendation"]["count"] == 1

    member.tiros_recommendable = False  # 隐私：不允许 Tiros 推荐我
    db.add(member)
    db.commit()
    session_id, _ = ask(client, headers, question)
    assert last_reply(db, session_id).content_json.get("recommendation") is None

    member.tiros_recommendable = True
    community = db.get(Community, uuid.UUID(community_id))
    assert community is not None
    community.allow_tiros = False  # 群设置关掉了 Tiros
    db.add_all([member, community])
    db.commit()
    session_id, _ = ask(client, headers, question)
    assert last_reply(db, session_id).content_json.get("recommendation") is None
