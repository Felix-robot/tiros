"""Shared posts travel as structured cards; the raw link never shows as the message."""

import uuid
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from app.messaging.share import clean_title, message_display_text, parse_share
from tests.api.test_v9_backend import direct_conversation, send

API = settings.API_V1_STR
POST_ID = "0b6c3a52-6f1e-4f43-9b7a-0d8c3f2e1a90"
LINK = f"http://localhost:5173/?post={POST_ID}"


def card(**extra: Any) -> dict[str, Any]:
    return {
        "type": "share",
        "kind": "post",
        "id": POST_ID,
        "title": "小明：今天\n\n去爬山了  好累",
        "sub": "",
        "link": LINK,
        "note": "",
        **extra,
    }


def test_direct_message_carries_share_card(client: TestClient, db: Session) -> None:
    requester, recipient, conversation = direct_conversation(client, db)
    sent = send(
        client,
        requester,
        conversation,
        f"[分享] 小明：今天\n{LINK}",
        content_json=card(),
    )
    assert sent["content_json"]["title"] == "小明：今天 去爬山了 好累"
    assert sent["content_json"]["kind"] == "post"
    with_address = send(
        client, requester, conversation, "x", content_json=card(sub=LINK[7:])
    )
    assert with_address["content_json"]["sub"] == ""
    url = f"{API}/conversations/{conversation}/messages"
    listed = client.get(url, headers=recipient).json()
    assert listed[-1]["content_json"]["link"] == LINK
    reply = send(client, recipient, conversation, "看到了", reply_to_id=sent["id"])
    assert reply["reply_to"]["preview"] == "[帖子] 小明：今天 去爬山了 好累"
    plain = send(client, requester, conversation, "普通消息")
    assert plain["content_json"] is None


def test_direct_message_rejects_bad_share_shapes(
    client: TestClient, db: Session
) -> None:
    requester, _, conversation = direct_conversation(client, db)
    url = f"{API}/conversations/{conversation}/messages"
    for bad in (
        {"type": "poll", "options": []},
        card(kind="video"),
        card(link="javascript:alert(1)"),
        card(title=" \n "),
        {"type": "share", "kind": "post"},
    ):
        res = client.post(
            url,
            headers=requester,
            json={
                "client_message_id": str(uuid.uuid4()),
                "content": "x",
                "content_json": bad,
            },
        )
        assert res.status_code == 422, bad


def test_long_titles_are_cut_and_legacy_text_parses() -> None:
    assert len(clean_title("字" * 100)) == 40
    legacy = f"[分享] 小红：第一行\n第二行\n{LINK}\n附言"
    assert parse_share(legacy) == {
        "kind": "post",
        "title": "小红：第一行 第二行",
        "note": "附言",
    }
    assert message_display_text(legacy) == "[帖子] 小红：第一行 第二行 附言"
    assert message_display_text(f"看这个 {LINK}", links=False) == "看这个 [链接]"
    assert message_display_text("[分享] 没有链接") == "[分享] 没有链接"
