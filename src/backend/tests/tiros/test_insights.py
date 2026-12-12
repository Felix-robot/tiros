"""产品文档包 4.1 「Tiros 眼中的 ta」 — acceptance scenarios."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import AgentMessage, AgentRun, AgentSession, utc_now
from app.core.config import settings
from app.models import User
from app.persona.insights import (
    GeneratedInsight,
    is_acceptable,
    maybe_generate_insights,
    parse_generated,
    take_insight_reminder,
)
from app.persona.models import ProfileInsight, ProfileInsightState
from tests.community.test_communities import authenticated_user
from tests.tiros.helpers import make_connection

API = settings.API_V1_STR


def add_messages(db: Session, user: User, count: int, *, sessions: int = 2) -> None:
    agent_sessions = []
    for _ in range(sessions):
        agent_session = AgentSession(owner_id=user.id)
        db.add(agent_session)
        agent_sessions.append(agent_session)
    db.flush()
    for index in range(count):
        agent_session = agent_sessions[index % sessions]
        agent_session.last_message_seq += 1
        db.add(
            AgentMessage(
                session_id=agent_session.id,
                seq=agent_session.last_message_seq,
                role="user",
                content=f"第{index}条：我在做 AI 小程序，想先列好步骤再核对细节",
            )
        )
        db.add(agent_session)
    db.commit()


def mine(client: TestClient, headers: dict[str, str]) -> Any:
    response = client.get(f"{API}/profiles/me/insights", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def test_nineteen_messages_show_hint_and_twenty_generate_pending(
    client: TestClient, db: Session
) -> None:
    user, headers = authenticated_user(client, db)
    _, viewer_headers = authenticated_user(client, db)
    add_messages(db, user, 19)
    assert maybe_generate_insights(db, user_id=user.id) == []
    state = mine(client, headers)
    assert state["items"] == []
    assert state["hint"] == "再多聊几次，Tiro 会更了解你"
    assert state["messages_needed"] == 1

    add_messages(db, user, 1)
    created = maybe_generate_insights(db, user_id=user.id)
    assert created
    per_category: dict[str, int] = {}
    for item in created:
        per_category[item.category] = per_category.get(item.category, 0) + 1
        assert len(item.text) <= 20
    assert all(count <= 3 for count in per_category.values())

    state = mine(client, headers)
    assert state["pending_count"] == len(created)
    assert state["hint"] == "Tiro 根据你们的对话整理了几条，你确认后才会展示给其他人"
    assert all(item["status"] == "PENDING" for item in state["items"])
    # Pending items never leave the API for anyone else.
    other = client.get(f"{API}/users/{user.id}/page", headers=viewer_headers).json()
    assert other["insights"] == []
    assert other["empty_hint"] == "ta 还没有留下什么"


def test_confirm_private_contacts_and_delete(client: TestClient, db: Session) -> None:
    user, headers = authenticated_user(client, db)
    contact, contact_headers = authenticated_user(client, db)
    _, stranger_headers = authenticated_user(client, db)
    make_connection(db, user.id, contact.id)
    db.commit()
    add_messages(db, user, 20)
    created = maybe_generate_insights(db, user_id=user.id)
    assert len(created) >= 3
    public, contacts_only, private = created[0], created[1], created[2]

    def decide(item: ProfileInsight, visibility: str) -> Any:
        response = client.post(
            f"{API}/profiles/me/insights/{item.id}:decide",
            headers=headers,
            json={"visibility": visibility},
        )
        assert response.status_code == 200, response.text
        return response.json()

    assert decide(public, "PUBLIC")["status"] == "CONFIRMED"
    decide(contacts_only, "CONTACTS")
    decide(private, "PRIVATE")

    def texts(viewer_headers: dict[str, str]) -> set[str]:
        body = client.get(f"{API}/users/{user.id}/page", headers=viewer_headers).json()
        return {item["text"] for item in body["insights"]}

    assert texts(stranger_headers) == {public.text}
    assert texts(contact_headers) == {public.text, contacts_only.text}
    assert texts(headers) == {public.text, contacts_only.text, private.text}

    # Other people cannot act on someone else's insight.
    foreign = client.post(
        f"{API}/profiles/me/insights/{public.id}:decide",
        headers=stranger_headers,
        json={"visibility": "PRIVATE"},
    )
    assert foreign.status_code == 404

    public_text = public.text
    deleted = client.delete(f"{API}/profiles/me/insights/{public.id}", headers=headers)
    assert deleted.status_code == 204
    assert texts(stranger_headers) == set()

    # Regeneration must not bring the deleted meaning back.
    regenerated = maybe_generate_insights(db, user_id=user.id, force=True)
    assert public_text not in {item.text for item in regenerated}
    remaining = db.exec(
        select(ProfileInsight).where(ProfileInsight.owner_id == user.id)
    ).all()
    assert public_text not in {item.text for item in remaining}


def test_edit_keeps_confirmation_and_rejects_sensitive_text(
    client: TestClient, db: Session
) -> None:
    user, headers = authenticated_user(client, db)
    add_messages(db, user, 20)
    item = maybe_generate_insights(db, user_id=user.id)[0]
    client.post(
        f"{API}/profiles/me/insights/{item.id}:decide",
        headers=headers,
        json={"visibility": "PUBLIC"},
    )
    edited = client.patch(
        f"{API}/profiles/me/insights/{item.id}",
        headers=headers,
        json={"text": "喜欢动手做 AI 产品"},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "CONFIRMED"
    assert edited.json()["visibility"] == "PUBLIC"

    sensitive = client.patch(
        f"{API}/profiles/me/insights/{item.id}",
        headers=headers,
        json={"text": "最近分手了想找事做"},
    )
    assert sensitive.status_code == 422
    too_long = client.patch(
        f"{API}/profiles/me/insights/{item.id}",
        headers=headers,
        json={"text": "字" * 21},
    )
    assert too_long.status_code == 422


def test_twenty_more_within_24h_do_not_regenerate(
    client: TestClient, db: Session
) -> None:
    user, _ = authenticated_user(client, db)
    add_messages(db, user, 20)
    assert maybe_generate_insights(db, user_id=user.id)
    add_messages(db, user, 20)
    assert maybe_generate_insights(db, user_id=user.id) == []
    state = db.get(ProfileInsightState, user.id)
    assert state is not None
    state.last_generated_at = utc_now() - timedelta(hours=25)
    db.add(state)
    db.commit()
    assert maybe_generate_insights(db, user_id=user.id)
    # +20 is required again right after a generation, even after 24 h.
    state = db.get(ProfileInsightState, user.id)
    assert state is not None
    state.last_generated_at = utc_now() - timedelta(hours=25)
    db.add(state)
    db.commit()
    add_messages(db, user, 5)
    assert maybe_generate_insights(db, user_id=user.id) == []


def test_reminder_is_mentioned_once(client: TestClient, db: Session) -> None:
    user, _ = authenticated_user(client, db)
    add_messages(db, user, 20)
    created = maybe_generate_insights(db, user_id=user.id)
    reminder = take_insight_reminder(db, user.id)
    db.commit()
    assert reminder is not None
    assert reminder["pending_count"] == len(created)
    assert reminder["action"] == {"label": "去看看", "target": "profile_insights"}
    assert take_insight_reminder(db, user.id) is None


def test_agent_run_triggers_generation_and_next_reply_has_reminder(
    client: TestClient, db: Session
) -> None:
    user, headers = authenticated_user(client, db)
    add_messages(db, user, 19)
    session_id = client.post(
        f"{API}/agent/sessions", headers=headers, json={"title": "画像"}
    ).json()["id"]

    def send(text: str) -> None:
        response = client.post(
            f"{API}/agent/sessions/{session_id}/runs",
            headers=headers,
            json={"message": {"client_message_id": str(uuid.uuid4()), "content": text}},
        )
        assert response.status_code == 202, response.text

    send("我想先把 AI 小程序的步骤列清楚")  # 20th user message
    assert mine(client, headers)["pending_count"] > 0
    send("你好")
    db.expire_all()
    replies = db.exec(
        select(AgentMessage)
        .where(
            AgentMessage.session_id == uuid.UUID(session_id),
            AgentMessage.role == "assistant",
        )
        .order_by(AgentMessage.seq)  # type: ignore[arg-type]
    ).all()
    assert "insight_reminder" not in replies[0].content_json
    assert replies[1].content_json["insight_reminder"]["badge"].startswith("有 ")


def test_generator_output_is_filtered() -> None:
    assert is_acceptable("做事思维缜密")
    for bad in (
        "性格内向焦虑",
        "比同龄人更聪明",
        "最近因为分手想找事做",
        "不擅长沟通",
        "对创业很有热情！",
    ):
        assert not is_acceptable(bad), bad
    assert is_acceptable("关注创业比赛")
    parsed = parse_generated(
        '```json\n{"items":[{"category":"style","text":"做事思维缜密","evidence":[1,"2"]},'
        '{"category":"OTHER","text":"x"}]}\n```'
    )
    assert parsed == [GeneratedInsight("STYLE", "做事思维缜密", [1, 2])]


def test_replaces_must_keep_meaning(client: TestClient, db: Session) -> None:
    from app.persona.insights import apply_generated

    user, headers = authenticated_user(client, db)
    add_messages(db, user, 20)
    item = maybe_generate_insights(db, user_id=user.id)[0]
    client.post(
        f"{API}/profiles/me/insights/{item.id}:decide",
        headers=headers,
        json={"visibility": "PUBLIC"},
    )
    db.refresh(item)
    original = item.text
    created = apply_generated(
        db,
        user_id=user.id,
        generated=[GeneratedInsight(item.category, "喜欢研究开源硬件", [], item.id)],
        existing=[item],
        exclusions=[],
    )
    db.commit()
    db.refresh(item)
    # A different meaning is not slipped into the confirmed public line.
    assert item.text == original
    assert [new.status for new in created] == ["PENDING"]
    assert item.evidence and all(len(value) == 36 for value in item.evidence)


def test_evidence_threshold_is_enforced_on_model_output() -> None:
    from app.persona.insights import has_enough_evidence

    session_of = {1: "s1", 2: "s1", 3: "s1", 4: "s2"}
    assert has_enough_evidence([1, 2, 3], session_of)  # 3 messages
    assert has_enough_evidence([1, 4], session_of)  # 2 sessions
    assert not has_enough_evidence([1, 2], session_of)
    assert not has_enough_evidence([1, 99, 98], session_of)  # unknown positions


def test_queue_mode_generates_insights_in_a_separate_worker_job(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent.models import OutboxEvent
    from app.agent.service import AgentService
    from app.worker import handle_outbox_event

    user, _ = authenticated_user(client, db)
    add_messages(db, user, 20)
    monkeypatch.setattr(settings, "TASK_QUEUE_MODE", "arq")
    run = AgentRun(
        session_id=db.exec(select(AgentSession).where(AgentSession.owner_id == user.id))
        .first()
        .id,
        user_id=user.id,
    )  # type: ignore[union-attr]
    db.add(run)
    db.commit()
    AgentService(db)._after_completed(run)
    assert (
        db.exec(select(ProfileInsight).where(ProfileInsight.owner_id == user.id)).all()
        == []
    )
    event = db.exec(
        select(OutboxEvent).where(
            OutboxEvent.event_type == "profile.insights.requested",
            OutboxEvent.aggregate_id == user.id,
        )
    ).one()
    handle_outbox_event(db, event)
    db.commit()
    assert db.exec(
        select(ProfileInsight).where(ProfileInsight.owner_id == user.id)
    ).all()
