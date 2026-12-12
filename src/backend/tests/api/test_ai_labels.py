"""AI 生成内容标识 (《人工智能生成合成内容标识办法》): explicit and implicit labels on Tiro output."""

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.ai_label import AI_HEADER
from app.messaging.share import validate_share_json
from tests.api.test_community_brief import brief_url, say
from tests.messaging.test_messaging import messaging_fixture


def test_tiro_output_is_labelled(client: TestClient, db: Session) -> None:
    owner, member, _, community_id, room_id = messaging_fixture(client, db)
    say(client, member, room_id, "上线时间定了，下周五")
    asked = say(client, member, room_id, "@Tiro 总结一下")
    items = client.get(f"/api/v1/rooms/{room_id}/messages", headers=owner).json()[
        "items"
    ]
    summary = items[-1]
    assert summary["kind"] == "TIROS_SUMMARY"
    assert summary["content_json"]["ai_generated"] is True
    assert "AI 生成" in summary["content"]
    lookup = client.get(
        f"/api/v1/rooms/{room_id}/messages/{asked.json()['id']}/tiros", headers=member
    )
    assert lookup.headers[AI_HEADER] == "1"

    draft = client.post(f"{brief_url(community_id)}:draft", headers=owner, json={})
    assert draft.headers[AI_HEADER] == "1" and draft.json()["ai_generated"] is True
    body = {
        k: draft.json()[k]
        for k in ("goal", "roles_needed", "requirements", "progress", "links")
    }
    saved = client.put(
        brief_url(community_id),
        headers={**owner, "If-Match": '"0"'},
        json={**body, "ai_assisted": True},
    )
    assert saved.status_code == 200, saved.text
    assert (
        client.get(brief_url(community_id), headers=member).json()["ai_assisted"]
        is True
    )
    applied = client.post(
        f"{brief_url(community_id)}:apply-summary",
        headers=owner,
        json={"message_id": summary["id"]},
    )
    assert "群聊总结 · AI 生成" in applied.json()["progress"]


def test_share_card_keeps_the_ai_flag() -> None:
    card = validate_share_json(
        {
            "type": "share",
            "kind": "post",
            "id": "p1",
            "title": "某人：一段 AI 写的文字",
            "sub": "含 AI 生成内容",
            "link": "https://tiro.tryalook.cn/?post=p1",
            "ai_generated": True,
        }
    )
    assert card is not None and card["ai_generated"] is True
