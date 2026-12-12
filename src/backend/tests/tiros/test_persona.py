"""产品文档包 4.2 三板块 + 标签 + 5 可见性 — acceptance scenarios."""

import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import AgentRun, AgentSession, MemoryProposal, Profile
from app.agent.schemas import ProfilePatchArgs
from app.agent.tools import ProposeProfilePatchTool, ToolContext
from app.core.config import settings
from app.persona.tag_library import PRESET_TAGS
from tests.community.test_communities import authenticated_user, create_community
from tests.tiros.test_invite_codes import code_of, join

API = settings.API_V1_STR

FULL_CARDS: dict[str, Any] = {
    "doing": {
        "status": "已有项目",
        "project": "校园二手书小程序",
        "progress": "验证中",
        "role": "产品负责人",
    },
    "help_wanted": {"options": ["找合伙人", "找用户"], "note": "缺一个后端同学"},
    "can_offer": {
        "projects": [{"text": "做过社团报名系统", "url": "https://example.com/a"}],
        "competitions": [{"text": "互联网+ 省赛银奖"}],
        "internships": [],
        "works": [],
    },
    "visibility": "PUBLIC",
}


def version_of(client: TestClient, headers: dict[str, str]) -> int:
    response = client.get(f"{API}/profiles/me/cards", headers=headers)
    assert response.status_code == 200
    return int(response.json()["version"])


def put_cards(
    client: TestClient, headers: dict[str, str], payload: dict[str, Any]
) -> Any:
    return client.put(
        f"{API}/profiles/me/cards",
        headers={**headers, "If-Match": f'"{version_of(client, headers)}"'},
        json=payload,
    )


def put_tags(
    client: TestClient, headers: dict[str, str], tags: list[str], featured: list[str]
) -> Any:
    return client.put(
        f"{API}/profiles/me/tags",
        headers={**headers, "If-Match": f'"{version_of(client, headers)}"'},
        json={"tags": tags, "featured": featured},
    )


def page(client: TestClient, headers: dict[str, str], user_id: uuid.UUID) -> Any:
    response = client.get(f"{API}/users/{user_id}/page", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_empty_states_for_self_and_others(client: TestClient, db: Session) -> None:
    owner, owner_headers = authenticated_user(client, db)
    _, viewer_headers = authenticated_user(client, db)
    mine = page(client, owner_headers, owner.id)
    assert mine["is_self"] is True
    assert mine["empty_hint"] == "还没有填写，去填写"
    theirs = page(client, viewer_headers, owner.id)
    assert theirs["empty_hint"] == "ta 还没有留下什么"
    cards = client.get(f"{API}/profiles/me/cards", headers=owner_headers).json()
    assert cards["is_empty"] is True and cards["visibility"] == "PUBLIC"


def test_cards_round_trip_visibility_switch_and_versions(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    _, viewer_headers = authenticated_user(client, db)
    saved = put_cards(client, owner_headers, FULL_CARDS)
    assert saved.status_code == 200, saved.text
    assert saved.json()["doing"]["project"] == "校园二手书小程序"
    assert saved.json()["is_empty"] is False
    assert saved.headers["ETag"] == f'"{saved.json()["version"]}"'

    visible = page(client, viewer_headers, owner.id)
    assert visible["cards"]["help_wanted"]["options"] == ["找合伙人", "找用户"]
    assert visible["cards_hidden"] is False

    private = put_cards(client, owner_headers, {**FULL_CARDS, "visibility": "PRIVATE"})
    assert private.status_code == 200
    hidden = page(client, viewer_headers, owner.id)
    assert hidden["cards"] is None and hidden["cards_hidden"] is True
    assert page(client, owner_headers, owner.id)["cards"] is not None

    stale = client.put(
        f"{API}/profiles/me/cards",
        headers={**owner_headers, "If-Match": '"1"'},
        json=FULL_CARDS,
    )
    assert stale.status_code == 412
    missing = client.put(
        f"{API}/profiles/me/cards", headers=owner_headers, json=FULL_CARDS
    )
    assert missing.status_code == 428


def test_card_limits_are_explicit_errors(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    too_long_project = {**FULL_CARDS, "doing": {"project": "长" * 31}}
    too_long_doing_summary = {**FULL_CARDS, "doing": {"summary": "做" * 301}}
    too_long_note = {
        **FULL_CARDS,
        "help_wanted": {"options": [], "note": "字" * 301},
    }
    too_long_offer_summary = {**FULL_CARDS, "can_offer": {"summary": "帮" * 301}}
    too_many = {
        **FULL_CARDS,
        "can_offer": {"projects": [{"text": f"p{i}"} for i in range(6)]},
    }
    bad_option = {**FULL_CARDS, "help_wanted": {"options": ["找对象"]}}
    bad_status = {**FULL_CARDS, "doing": {"status": "躺平"}}
    bad_url = {
        **FULL_CARDS,
        "can_offer": {"works": [{"text": "作品", "url": "javascript:alert(1)"}]},
    }
    for payload in (
        too_long_project,
        too_long_doing_summary,
        too_long_note,
        too_long_offer_summary,
        too_many,
        bad_option,
        bad_status,
        bad_url,
    ):
        response = put_cards(client, headers, payload)
        assert response.status_code == 422, payload
        assert response.json()["errors"], response.text
    # Nothing was silently truncated or stored.
    assert client.get(f"{API}/profiles/me/cards", headers=headers).json()["is_empty"]


def test_tags_library_limits_and_stranger_view(client: TestClient, db: Session) -> None:
    owner, owner_headers = authenticated_user(client, db)
    library = client.get(f"{API}/tag-library").json()
    assert len(library["direction"]) == 28
    assert len(library["skill"]) == 32
    assert len(library["identity"]) == 20
    assert len(PRESET_TAGS) == 80

    eleven = put_tags(client, owner_headers, [f"标签{i}" for i in range(11)], [])
    assert eleven.status_code == 422
    not_subset = put_tags(client, owner_headers, ["AI 应用"], ["后端开发"])
    assert not_subset.status_code == 422
    four_featured = put_tags(
        client, owner_headers, ["a", "b", "c", "d"], ["a", "b", "c", "d"]
    )
    assert four_featured.status_code == 422

    tags = ["AI 应用", "后端开发", "我的自定义标签", "竞赛选手", "已有项目"]
    saved = put_tags(client, owner_headers, tags, ["竞赛选手"])
    assert saved.status_code == 200, saved.text
    # Featured defaults fill up to three in the user's order.
    assert saved.json()["featured"] == ["竞赛选手", "AI 应用", "后端开发"]

    _, stranger_headers = authenticated_user(client, db)
    stranger_view = page(client, stranger_headers, owner.id)
    assert stranger_view["tags"] == ["竞赛选手", "AI 应用", "后端开发"]

    community_id = str(create_community(client, owner_headers)["id"])
    code = code_of(client, owner_headers, community_id)["code"]
    _, peer_headers = authenticated_user(client, db)
    assert join(client, peer_headers, code).status_code == 200
    assert page(client, peer_headers, owner.id)["tags"] == tags


def test_agent_prefill_only_applies_after_user_saves(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    _, viewer_headers = authenticated_user(client, db)
    agent_session = AgentSession(owner_id=owner.id)
    db.add(agent_session)
    db.commit()
    tool = ProposeProfilePatchTool()
    agent_run = AgentRun(session_id=agent_session.id, user_id=owner.id)
    db.add(agent_run)
    db.commit()
    context = ToolContext(
        session=db,
        user_id=owner.id,
        agent_session_id=agent_session.id,
        run_id=agent_run.id,
    )
    invalid = tool.execute(
        context, ProfilePatchArgs(cards={"doing": {"project": "长" * 40}})
    )
    assert invalid.ok is False and invalid.code == "PROFILE_PATCH_INVALID"

    result = tool.execute(
        context,
        ProfilePatchArgs(
            cards={
                "help_wanted": {"options": ["找用户"], "note": "想找 20 个种子用户"}
            },
            tags=["教育", "小程序开发"],
        ),
    )
    assert result.data["hint"] == "根据你和 Tiro 的对话预填了内容，保存后才会生效"
    db.commit()
    assert result.ok is True
    proposal_id = result.data["proposal_id"]

    # Not saved yet: nothing visible to anyone, including the owner's cards.
    assert (
        page(client, viewer_headers, owner.id)["cards"]["help_wanted"]["options"] == []
    )
    assert (
        client.get(f"{API}/profiles/me/tags", headers=owner_headers).json()["tags"]
        == []
    )

    approved = client.post(
        f"{API}/agent/memory-proposals/{proposal_id}:approve", headers=owner_headers
    )
    assert approved.status_code == 200, approved.text
    view = page(client, viewer_headers, owner.id)
    assert view["cards"]["help_wanted"] == {
        "options": ["找用户"],
        "note": "想找 20 个种子用户",
    }
    assert set(view["tags"]) == {"教育", "小程序开发"}
    proposal = db.get(MemoryProposal, uuid.UUID(proposal_id))
    db.refresh(proposal)
    assert proposal is not None and proposal.status == "APPROVED"
    profile = db.exec(select(Profile).where(Profile.owner_id == owner.id)).one()
    assert profile.cards_visibility == "PUBLIC"


def test_unknown_user_page_is_404(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    response = client.get(f"{API}/users/{uuid.uuid4()}/page", headers=headers)
    assert response.status_code == 404


def test_descriptive_three_boards_only_round_trip(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    _, viewer_headers = authenticated_user(client, db)
    payload = {
        "doing": {"summary": "在做 AI 原生社群产品，擅长全栈和产品设计。"},
        "help_wanted": {"note": "寻找对社群增长和商业化有经验的伙伴聊聊。"},
        "can_offer": {"summary": "可以帮大家看 MVP 架构，也可以对接高校创业社群资源。"},
        "visibility": "PUBLIC",
    }
    saved = put_cards(client, owner_headers, payload)
    assert saved.status_code == 200, saved.text
    body = saved.json()
    assert body["is_empty"] is False
    assert body["doing"]["summary"] == payload["doing"]["summary"]
    assert body["help_wanted"]["note"] == payload["help_wanted"]["note"]
    assert body["can_offer"]["summary"] == payload["can_offer"]["summary"]

    view = page(client, viewer_headers, owner.id)
    assert view["cards"]["doing"]["summary"] == payload["doing"]["summary"]
    assert view["cards"]["can_offer"]["summary"] == payload["can_offer"]["summary"]
    assert view["empty_hint"] is None
