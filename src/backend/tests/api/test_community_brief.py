"""Round 4: 项目说明 (community brief), Tiros drafts and @Tiros 总结."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import AiTokenUsage, utc_now
from app.core.config import settings
from app.messaging.models import CommunityMessage
from tests.community.test_communities import current_code
from tests.messaging.test_messaging import messaging_fixture

API = settings.API_V1_STR


def brief_url(community_id: str) -> str:
    return f"{API}/communities/{community_id}/brief"


def say(client: TestClient, headers: dict[str, str], room_id: str, text: str) -> Any:
    sent = client.post(
        f"{API}/rooms/{room_id}/messages",
        headers=headers,
        json={"client_message_id": str(uuid.uuid4()), "content": text},
    )
    assert sent.status_code == 201, sent.text
    return sent


def test_brief_is_read_by_members_and_written_by_managers(
    client: TestClient, db: Session
) -> None:
    owner, member, outsider, community_id, _ = messaging_fixture(client, db)
    url = brief_url(community_id)
    empty = client.get(url, headers=member)
    assert empty.status_code == 200
    assert empty.json()["version"] == 0 and empty.json()["can_edit"] is False
    assert client.get(url, headers=outsider).status_code == 404
    brief = {
        "goal": "做一个校园二手书小程序",
        "roles_needed": "前端 1 人，设计 1 人",
        "requirements": "每周 5 小时",
        "progress": "原型已完成",
        "links": [{"title": "原型", "url": "https://example.com/proto"}],
    }
    assert (
        client.put(url, headers={**member, "If-Match": '"0"'}, json=brief).status_code
        == 403
    )
    saved = client.put(url, headers={**owner, "If-Match": '"0"'}, json=brief)
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 1 and saved.json()["can_edit"] is True
    assert client.get(url, headers=member).json()["goal"] == brief["goal"]
    assert (
        client.put(url, headers={**owner, "If-Match": '"0"'}, json=brief).status_code
        == 412
    )
    assert client.put(url, headers=owner, json=brief).status_code == 428
    bad_link = {**brief, "links": [{"title": "x", "url": "javascript:alert(1)"}]}
    assert (
        client.put(url, headers={**owner, "If-Match": '"1"'}, json=bad_link).status_code
        == 422
    )
    too_many = {**brief, "links": [brief["links"][0]] * 11}
    assert (
        client.put(url, headers={**owner, "If-Match": '"1"'}, json=too_many).status_code
        == 422
    )
    phone = {**brief, "requirements": "有意向加我 13812345678"}
    blocked = client.put(url, headers={**owner, "If-Match": '"1"'}, json=phone)
    assert (
        blocked.status_code == 422 and blocked.json()["code"] == "BRIEF_SENSITIVE_INFO"
    )
    # People opening a join link see what the project is.
    code = current_code(client, owner, community_id)["token"]
    preview = client.get(f"{API}/invite-codes/{code}/preview", headers=outsider)
    assert preview.status_code == 200, preview.text
    assert preview.json()["brief_goal"] == brief["goal"]
    assert preview.json()["brief_roles_needed"] == brief["roles_needed"]


def test_tiros_drafts_the_brief_without_inventing_links(
    client: TestClient, db: Session
) -> None:
    owner, member, _, community_id, room_id = messaging_fixture(client, db)
    say(client, member, room_id, "我们需要一个会 Flutter 的前端")
    say(client, owner, room_id, "原型已经完成，地址 https://example.com/demo")
    draft = client.post(
        f"{brief_url(community_id)}:draft",
        headers=owner,
        json={"notes": "做一个帮同学找学习搭子的应用"},
    )
    assert draft.status_code == 200, draft.text
    body = draft.json()
    assert body["goal"] == "做一个帮同学找学习搭子的应用"
    assert "Flutter" in body["roles_needed"]
    assert [link["url"] for link in body["links"]] == ["https://example.com/demo"]
    assert body["message_count"] == 2
    # Nothing is saved.
    assert client.get(brief_url(community_id), headers=owner).json()["version"] == 0
    assert db.exec(
        select(AiTokenUsage).where(AiTokenUsage.source == "BRIEF_DRAFT")
    ).first()
    assert (
        client.post(
            f"{brief_url(community_id)}:draft", headers=member, json={}
        ).status_code
        == 403
    )


def test_tiros_summary_is_posted_throttled_and_applied_to_the_brief(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner, member, _, community_id, room_id = messaging_fixture(client, db)
    say(client, member, room_id, "上线时间定了，下周五")
    say(client, owner, room_id, "我来写接口文档")
    say(client, member, room_id, "logo 用哪个版本？")
    asked = say(client, member, room_id, "@Tiro 总结一下")
    assert asked.headers["X-Tiros-Summary"] == "queued"
    items = client.get(f"{API}/rooms/{room_id}/messages", headers=owner).json()["items"]
    summary = items[-1]
    assert summary["kind"] == "TIROS_SUMMARY"
    assert summary["reply_to_id"] == asked.json()["id"]
    data = summary["content_json"]
    assert data["type"] == "tiros_summary" and data["message_count"] == 3
    assert data["decisions"] == ["上线时间定了，下周五"]
    assert data["todos"][0]["text"] == "写接口文档" and data["todos"][0]["owner"]
    assert data["open_questions"] == ["logo 用哪个版本？"]
    assert "待办" in summary["content"]
    # The find-people lookup stays out of summary requests.
    lookup = client.get(
        f"{API}/rooms/{room_id}/messages/{asked.json()['id']}/tiros", headers=member
    )
    assert lookup.status_code == 200 and lookup.json()["candidates"] == []
    # One per room per 2 minutes; a summary cannot be edited.
    again = say(client, owner, room_id, "@Tiros 再整理一下")
    assert again.headers["X-Tiros-Summary"] == "rate_limited"
    edit = client.patch(
        f"{API}/messages/{summary['id']}",
        headers=member,
        json={"content": "改掉", "expected_version": 1},
    )
    assert edit.status_code == 409
    assert db.exec(
        select(AiTokenUsage).where(AiTokenUsage.source == "GROUP_SUMMARY")
    ).first()

    url = f"{brief_url(community_id)}:apply-summary"
    assert (
        client.post(url, headers=member, json={"message_id": summary["id"]}).status_code
        == 403
    )
    applied = client.post(url, headers=owner, json={"message_id": summary["id"]})
    assert applied.status_code == 200, applied.text
    assert "已定：上线时间定了，下周五" in applied.json()["progress"]
    assert "待办：写接口文档" in applied.json()["progress"]
    plain = client.post(url, headers=owner, json={"message_id": items[0]["id"]})
    assert plain.status_code == 404

    # Over the daily budget no summary is made.
    row = db.get(CommunityMessage, uuid.UUID(summary["id"]))
    assert row is not None
    row.created_at = utc_now() - timedelta(minutes=3)
    db.add(row)
    db.commit()
    monkeypatch.setattr(settings, "AGENT_DAILY_TOKENS_PER_USER", 0)
    over = say(client, member, room_id, "@Tiros 纪要")
    assert over.headers["X-Tiros-Summary"] == "quota_exceeded"
