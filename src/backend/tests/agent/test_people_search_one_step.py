"""一键找人: a people-search message shows matching people in the same run.

No draft and no approval for searching; publishing a request stays optional and
still needs approval; only people the user may see are ever returned.
"""

import time
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent import people_finder
from app.agent.models import (
    AgentApproval,
    AgentMessage,
    AgentRun,
    DemandRequest,
    UserBlock,
)
from app.agent.people_finder import CLARIFY_REPLY, search_terms
from app.community.models import CommunityProfileProjection
from app.content.profiles import PublicProfile, PublicProfileTag
from app.core.config import settings
from app.models import User
from tests.community.test_communities import (
    authenticated_user,
    create_community,
    current_code,
    join_code,
)

API = settings.API_V1_STR


def public_page(
    db: Session,
    user: User,
    *,
    name: str,
    headline: str = "",
    bio: str = "",
    tags: tuple[str, ...] = (),
    search_visible: bool = True,
    recommend_visible: bool = True,
    visibility: str = "PUBLIC",
) -> PublicProfile:
    page = PublicProfile(
        user_id=user.id,
        handle=f"p{uuid.uuid4().hex[:12]}",
        display_name=name,
        headline=headline,
        bio=bio,
        visibility=visibility,
        search_visible=search_visible,
        recommend_visible=recommend_visible,
    )
    db.add(page)
    for tag in tags:
        db.add(
            PublicProfileTag(user_id=user.id, text=tag, normalized_tag=tag.casefold())
        )
    db.commit()
    return page


def ask(client: TestClient, headers: dict[str, str], text: str) -> uuid.UUID:
    session = client.post(
        f"{API}/agent/sessions", headers=headers, json={"title": "找人"}
    )
    assert session.status_code == 201, session.text
    cmid = str(uuid.uuid4())
    response = client.post(
        f"{API}/agent/sessions/{session.json()['id']}/runs",
        headers={**headers, "Idempotency-Key": cmid},
        json={
            "message": {"client_message_id": cmid, "content": text},
            # what the Tiros app sends with every message
            "client_context": {"match_after_publish": True},
        },
    )
    assert response.status_code == 202, response.text
    return uuid.UUID(response.json()["id"])


def finished(db: Session, run_id: uuid.UUID) -> tuple[AgentRun, AgentMessage | None]:
    db.expire_all()
    run = db.get(AgentRun, run_id)
    assert run is not None
    reply = db.exec(
        select(AgentMessage).where(
            AgentMessage.run_id == run_id, AgentMessage.role == "assistant"
        )
    ).first()
    return run, reply


def test_search_terms_keep_the_skill_only() -> None:
    assert search_terms("帮我找一个做设计的同学") == ["设计"]
    assert search_terms("找个会剪辑的") == ["剪辑"]
    assert search_terms("有没有会 Python 的同学") == ["python"]
    assert search_terms("帮我找个人") == []
    assert search_terms("找个靠谱的人") == []


def test_people_search_shows_matches_at_once_without_draft_or_approval(
    client: TestClient, db: Session
) -> None:
    me, headers = authenticated_user(client, db)
    designer, _ = authenticated_user(client, db)
    coder, _ = authenticated_user(client, db)
    public_page(
        db, designer, name="设计林同学", headline="UI 设计 · 海报", tags=("平面设计",)
    )
    public_page(db, coder, name="后端王同学", headline="Go 后端", tags=("后端开发",))

    run_id = ask(client, headers, "帮我找一个做设计的同学")
    run, reply = finished(db, run_id)

    assert run.status == "COMPLETED"
    assert reply is not None
    card = reply.content_json
    assert card["type"] == "people_search"
    ids = [item["user_id"] for item in card["candidates"]]
    assert str(designer.id) in ids
    assert str(coder.id) not in ids
    assert str(me.id) not in ids
    hit = next(
        item for item in card["candidates"] if item["user_id"] == str(designer.id)
    )
    assert hit["name"] == "设计林同学"
    assert hit["handle"]
    assert hit["headline"] == "UI 设计 · 海报"
    assert any("平面设计" in reason for reason in hit["reasons"])
    assert "设计" in reply.content
    # nothing drafted, published or waiting for approval
    assert (
        db.exec(select(AgentApproval).where(AgentApproval.run_id == run_id)).first()
        is None
    )
    assert (
        db.exec(select(DemandRequest).where(DemandRequest.owner_id == me.id)).first()
        is None
    )
    assert run.model_calls == 0


def test_short_vague_skill_message_still_searches(
    client: TestClient, db: Session
) -> None:
    _, headers = authenticated_user(client, db)
    editor, _ = authenticated_user(client, db)
    public_page(db, editor, name="剪辑小陈", bio="会剪辑 vlog 和宣传片")

    run_id = ask(client, headers, "找个会剪辑的")
    run, reply = finished(db, run_id)

    assert run.status == "COMPLETED"
    assert reply is not None
    assert reply.content_json["type"] == "people_search"
    assert str(editor.id) in [
        item["user_id"] for item in reply.content_json["candidates"]
    ]


def test_people_the_user_may_not_see_are_never_returned(
    client: TestClient, db: Session
) -> None:
    check_only_visible_people(client, db, "量子折纸")


def check_only_visible_people(client: TestClient, db: Session, term: str) -> None:
    me, headers = authenticated_user(client, db)
    visible, _ = authenticated_user(client, db)
    no_search, _ = authenticated_user(client, db)
    no_recommend, _ = authenticated_user(client, db)
    private, _ = authenticated_user(client, db)
    opted_out, _ = authenticated_user(client, db)
    blocked, _ = authenticated_user(client, db)
    inactive, _ = authenticated_user(client, db)
    public_page(db, visible, name="看得到", headline=term)
    public_page(db, no_search, name="不让搜", headline=term, search_visible=False)
    public_page(
        db, no_recommend, name="不让推荐", headline=term, recommend_visible=False
    )
    public_page(db, private, name="私密主页", headline=term, visibility="PRIVATE")
    public_page(db, opted_out, name="关了推荐", headline=term)
    public_page(db, blocked, name="屏蔽了", headline=term)
    public_page(db, inactive, name="停用", headline=term)
    opted_out.tiros_recommendable = False
    inactive.is_active = False
    db.add(opted_out)
    db.add(inactive)
    db.add(UserBlock(blocker_id=blocked.id, blocked_id=me.id))
    db.commit()

    run_id = ask(client, headers, f"帮我找一个会{term}的同学")
    _, reply = finished(db, run_id)

    assert reply is not None
    assert [item["user_id"] for item in reply.content_json["candidates"]] == [
        str(visible.id)
    ]


def test_co_members_with_a_published_card_are_found_others_are_not(
    client: TestClient, db: Session
) -> None:
    _, headers = authenticated_user(client, db)
    member, member_headers = authenticated_user(client, db)
    draft_member, draft_headers = authenticated_user(client, db)
    outsider, outsider_headers = authenticated_user(client, db)
    community_id = str(create_community(client, headers)["id"])
    code = str(current_code(client, headers, community_id)["token"])
    assert (
        join_code(client, member_headers, code, key=f"j-{uuid.uuid4()}").status_code
        == 200
    )
    assert (
        join_code(client, draft_headers, code, key=f"j-{uuid.uuid4()}").status_code
        == 200
    )
    other_id = str(create_community(client, outsider_headers)["id"])
    term = "无人机航拍"
    for person, status, where in (
        (member, "PUBLISHED", community_id),
        (draft_member, "DRAFT", community_id),
        (outsider, "PUBLISHED", other_id),
    ):
        db.add(
            CommunityProfileProjection(
                community_id=uuid.UUID(where),
                user_id=person.id,
                status=status,
                headline=f"做{term}",
                shared_fields=["headline"],
            )
        )
    db.commit()

    run_id = ask(client, headers, f"有没有会{term}的同学")
    _, reply = finished(db, run_id)

    assert reply is not None
    candidates = reply.content_json["candidates"]
    assert [item["user_id"] for item in candidates] == [str(member.id)]
    assert any("同在" in reason for reason in candidates[0]["reasons"])
    # no public page: no handle, so nothing that needs one is offered
    assert candidates[0]["handle"] is None


def test_zero_results_say_so_and_offer_publishing(
    client: TestClient, db: Session
) -> None:
    me, headers = authenticated_user(client, db)

    run_id = ask(client, headers, "帮我找一个会 zq7xkw 的同学")
    run, reply = finished(db, run_id)

    assert run.status == "COMPLETED"
    assert reply is not None
    assert reply.content_json["type"] == "people_search"
    assert reply.content_json["count"] == 0
    assert reply.content_json["candidates"] == []
    assert reply.content.startswith("还没找到合适的")
    assert "把需求发出去" in reply.content
    assert (
        db.exec(select(DemandRequest).where(DemandRequest.owner_id == me.id)).first()
        is None
    )


def test_too_vague_asks_one_short_question(client: TestClient, db: Session) -> None:
    me, headers = authenticated_user(client, db)

    run_id = ask(client, headers, "帮我找个人")
    run, reply = finished(db, run_id)

    assert run.status == "COMPLETED"
    assert reply is not None
    assert reply.content == CLARIFY_REPLY
    assert reply.content.count("？") == 1
    assert not reply.content_json
    assert run.tool_calls == 0
    assert (
        db.exec(select(DemandRequest).where(DemandRequest.owner_id == me.id)).first()
        is None
    )


def test_publishing_the_need_still_requires_approval(
    client: TestClient, db: Session
) -> None:
    me, headers = authenticated_user(client, db)

    run_id = ask(client, headers, "把需求发出去：帮我找一个做设计的同学")
    run, _ = finished(db, run_id)

    assert run.status == "AWAITING_APPROVAL"
    request = db.exec(
        select(DemandRequest).where(DemandRequest.owner_id == me.id)
    ).one()
    assert request.status == "DRAFT"
    assert request.raw_text == "帮我找一个做设计的同学"
    approval = db.exec(
        select(AgentApproval).where(AgentApproval.run_id == run_id)
    ).one()
    assert approval.action_type == "PUBLISH_REQUEST"

    rejected = client.post(
        f"{API}/agent/approvals/{approval.id}:reject",
        headers=headers,
        json={"version": approval.version, "reason": "先不发"},
    )
    assert rejected.status_code == 200, rejected.text
    db.expire_all()
    assert db.get(DemandRequest, request.id).status == "DRAFT"  # type: ignore[union-attr]

    run_id = ask(client, headers, "把需求发出去：帮我找一个做设计的同学")
    db.expire_all()
    approval = db.exec(
        select(AgentApproval).where(AgentApproval.run_id == run_id)
    ).one()
    approved = client.post(
        f"{API}/agent/approvals/{approval.id}:approve",
        headers=headers,
        json={"version": approval.version},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "COMPLETED"
    run, reply = finished(db, run_id)
    assert reply is not None and reply.content == "需求已发布。"
    assert (
        "match_run_id" in reply.content_json or "match_request_id" in reply.content_json
    )


# --------------------------------------------------------------------------
# Query understanding: model terms + synonyms, rules as the silent fallback
# --------------------------------------------------------------------------


def stub_model(
    monkeypatch: pytest.MonkeyPatch,
    answer: dict[str, Any] | Exception,
    delay: float = 0,
) -> list[str]:
    """Replace the model call; returns the messages it was asked about."""

    seen: list[str] = []

    def fake_run_json_task(
        _system: str, payload: dict[str, Any], _fake: Any, **limits: Any
    ) -> tuple[dict[str, Any], int]:
        seen.append(payload["message"])
        assert limits["timeout"] <= 4 and limits["max_tokens"] <= 300
        if delay:
            time.sleep(delay)
        if isinstance(answer, Exception):
            raise answer
        return dict(answer), 120

    monkeypatch.setattr(people_finder, "run_json_task", fake_run_json_task)
    return seen


def test_meal_buddy_searches_at_once_without_asking(
    client: TestClient, db: Session
) -> None:
    _, headers = authenticated_user(client, db)
    foodie, _ = authenticated_user(client, db)
    coder, _ = authenticated_user(client, db)
    public_page(db, foodie, name="探店小周", bio="周末喜欢探店，常约饭")
    public_page(db, coder, name="后端王同学", headline="Go 后端")

    run_id = ask(client, headers, "想找一个饭搭子")
    run, reply = finished(db, run_id)

    assert run.status == "COMPLETED"
    assert reply is not None
    assert reply.content != CLARIFY_REPLY
    assert reply.content.startswith("找到 ")
    assert "位可能合适的饭搭子" in reply.content
    card = reply.content_json
    ids = [item["user_id"] for item in card["candidates"]]
    assert str(foodie.id) in ids and str(coder.id) not in ids
    hit = card["candidates"][ids.index(str(foodie.id))]
    assert any("探店" in r or "约饭" in r for r in hit["reasons"])
    assert run.tool_calls == 1 and run.model_calls == 0


def test_cut_video_finds_a_video_editing_profile_first(
    client: TestClient, db: Session
) -> None:
    _, headers = authenticated_user(client, db)
    editor, _ = authenticated_user(client, db)
    watcher, _ = authenticated_user(client, db)
    public_page(db, editor, name="剪辑小陈", headline="视频剪辑", tags=("视频剪辑",))
    public_page(db, watcher, name="随便看看", bio="平时喜欢看视频")

    run_id = ask(client, headers, "帮我找个会剪视频的人")
    _, reply = finished(db, run_id)

    assert reply is not None
    ids = [item["user_id"] for item in reply.content_json["candidates"]]
    assert str(editor.id) in ids
    assert str(watcher.id) not in ids or ids.index(str(editor.id)) < ids.index(
        str(watcher.id)
    )
    hit = reply.content_json["candidates"][ids.index(str(editor.id))]
    assert any("视频剪辑" in r for r in hit["reasons"])
    assert "会剪视频的同学" in reply.content


def test_model_terms_find_what_rules_cannot(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = stub_model(
        monkeypatch,
        {
            "intent_summary": "找会做演示文稿的同学",
            "who": "会做 PPT 的同学",
            "terms": ["PPT", "演示文稿", "Keynote", "汇报"],
            "too_vague": False,
        },
    )
    _, headers = authenticated_user(client, db)
    maker, _ = authenticated_user(client, db)
    public_page(db, maker, name="小林", headline="Keynote 重度用户")

    run_id = ask(client, headers, "谁能帮我把幻灯片做漂亮点，帮我找个同学")
    run, reply = finished(db, run_id)

    assert seen  # the model was asked, once
    assert len(seen) == 1
    assert reply is not None
    assert [item["user_id"] for item in reply.content_json["candidates"]] == [
        str(maker.id)
    ]
    assert reply.content == "找到 1 位可能合适的会做 PPT 的同学："
    assert reply.content_json["intent_summary"] == "找会做演示文稿的同学"
    assert run.checkpoint["people_query"]["source"] == "llm"
    assert run.input_tokens >= 120


@pytest.mark.parametrize("failure", ["timeout", "error", "garbage"])
def test_model_slow_or_failing_falls_back_to_rules(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    monkeypatch.setattr(people_finder, "QUERY_TIMEOUT_SECONDS", 0.3)
    if failure == "timeout":
        stub_model(monkeypatch, {"terms": ["不相关"], "too_vague": True}, delay=1.5)
    elif failure == "error":
        stub_model(monkeypatch, RuntimeError("provider down"))
    else:
        stub_model(monkeypatch, {"terms": "not a list", "too_vague": "maybe"})
    _, headers = authenticated_user(client, db)
    editor, _ = authenticated_user(client, db)
    public_page(db, editor, name="剪辑小陈", tags=("视频剪辑",))

    started = time.perf_counter()
    run_id = ask(client, headers, "帮我找个会剪视频的人")
    elapsed = time.perf_counter() - started
    run, reply = finished(db, run_id)

    assert reply is not None
    assert str(editor.id) in [
        item["user_id"] for item in reply.content_json["candidates"]
    ]
    if failure == "timeout":
        assert run.checkpoint["people_query"]["source"] == "rules"
        assert run.checkpoint["people_query"]["fallback_reason"] == "timeout"
        assert elapsed < 1.4  # did not wait for the slow model


def test_model_cannot_turn_a_clear_target_into_a_question(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_model(monkeypatch, {"terms": [], "too_vague": True})
    _, headers = authenticated_user(client, db)

    run_id = ask(client, headers, "想找一个饭搭子")
    _, reply = finished(db, run_id)

    assert reply is not None
    assert reply.content != CLARIFY_REPLY
    assert reply.content_json["type"] == "people_search"
    assert "饭搭子" in reply.content


def test_vague_request_asks_once_with_the_model_on(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub_model(
        monkeypatch, {"intent_summary": "找人", "terms": ["同学"], "too_vague": True}
    )
    _, headers = authenticated_user(client, db)

    run_id = ask(client, headers, "帮我找个人")
    run, reply = finished(db, run_id)

    assert reply is not None and reply.content == CLARIFY_REPLY
    assert reply.content.count("？") == 1
    assert run.tool_calls == 0


def test_privacy_filters_hold_with_model_terms(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    term = "星际刺绣"
    stub_model(
        monkeypatch,
        {"who": "会刺绣的同学", "terms": [term, "刺绣"], "too_vague": False},
    )
    check_only_visible_people(client, db, term)


def test_group_words_and_tiro_mention_are_not_search_terms() -> None:
    assert search_terms("@Tiro 群里谁会做小程序？") == ["小程序"]
    assert search_terms("群友里有没有做设计的") == ["设计"]
