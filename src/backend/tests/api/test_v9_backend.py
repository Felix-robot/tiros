"""Round-3: backend support for V9 screens that the API lacked."""

import hashlib
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.agent.models import Offer, utc_now
from app.core.config import settings
from app.messaging.models import DirectMessage
from tests.api.test_launch_fixes import accepted_connection, create_post, public_page
from tests.community.test_communities import authenticated_user, create_community
from tests.content.test_media import image_bytes
from tests.marketplace.test_marketplace import (
    create_offer,
    create_open_request,
    new_user,
    run_match,
)

API = settings.API_V1_STR


def update_page(
    client: TestClient, headers: dict[str, str], data: dict[str, Any]
) -> dict[str, Any]:
    current = client.get(f"{API}/profiles/me/public", headers=headers).json()
    saved = client.put(
        f"{API}/profiles/me/public",
        headers={**headers, "If-Match": f'"{current["version"]}"'},
        json=data,
    )
    assert saved.status_code == 200, saved.text
    return saved.json()


# 1. match candidates carry the owner's card -------------------------------


def test_match_candidate_shows_owner_only_when_recommendable(
    client: TestClient, db: Session
) -> None:
    owner_id, owner = new_user(client, db)
    _, requester = new_user(client, db)
    handle, data = public_page(
        client,
        owner,
        search_visible=True,
        recommend_visible=True,
        institution="华中科技大学",
        headline="做 Flutter 和小程序",
    )
    offer = create_offer(client, owner, title="候选人名片测试")
    request = create_open_request(client, requester)

    def candidate() -> dict[str, Any]:
        _, items = run_match(client, requester, str(request["id"]))
        return next(item for item in items if item["offer_id"] == offer["id"])

    shown = candidate()
    assert shown["user_id"] == str(owner_id)
    assert shown["handle"] == handle and shown["display_name"] == "测试"
    assert shown["headline"] == "做 Flutter 和小程序"
    assert shown["institution"] == "华中科技大学"
    data["recommend_visible"] = False
    update_page(client, owner, data)
    hidden = candidate()
    assert hidden["user_id"] is None and hidden["handle"] is None
    assert hidden["display_name"] is None and hidden["institution"] is None
    row = db.get(Offer, uuid.UUID(str(offer["id"])))
    assert row is not None
    row.status = "CLOSED"
    db.add(row)
    db.commit()


# 2. directory --------------------------------------------------------------


def test_directory_shows_headline_and_institution_of_public_pages(
    client: TestClient, db: Session
) -> None:
    owner_user, owner = authenticated_user(client, db)
    owner_id = owner_user.id
    community = create_community(client, owner)
    _, data = public_page(client, owner, institution="武汉大学", headline="产品经理")

    def me() -> dict[str, Any]:
        page = client.get(
            f"{API}/communities/{community['id']}/directory", headers=owner
        ).json()
        return next(item for item in page["items"] if item["user_id"] == str(owner_id))

    assert me()["headline"] == "产品经理" and me()["institution"] == "武汉大学"
    data["visibility"] = "PRIVATE"
    update_page(client, owner, data)
    assert me()["headline"] is None and me()["institution"] is None


# 3 + 7. comments -------------------------------------------------------------


def test_comment_delete_keeps_threads_and_counts_consistent(
    client: TestClient, db: Session
) -> None:
    _, author = new_user(client, db)
    _, commenter = new_user(client, db)
    _, replier = new_user(client, db)
    _, outsider = new_user(client, db)
    public_page(client, commenter, institution="清华大学")
    post = create_post(client, author)
    url = f"{API}/posts/{post['id']}/comments"

    def comment(headers: dict[str, str], body: str, parent: str | None = None) -> str:
        made = client.post(
            url,
            headers=headers,
            json={
                "client_comment_id": str(uuid.uuid4()),
                "body": body,
                "parent_id": parent,
            },
        )
        assert made.status_code == 201, made.text
        return str(made.json()["id"])

    top = comment(commenter, "顶层评论")
    reply = comment(replier, "回复", top)
    listed = client.get(url, headers=outsider).json()
    first = next(item for item in listed if item["id"] == top)
    assert first["author_display_name"] == "测试" and first["author_handle"]
    assert first["deleted"] is False
    assert client.delete(f"{API}/comments/{top}", headers=outsider).status_code == 403
    # The post's author may remove any comment under it.
    assert client.delete(f"{API}/comments/{top}", headers=author).status_code == 204
    listed = client.get(url, headers=outsider).json()
    shown = next(item for item in listed if item["id"] == top)
    assert shown["deleted"] is True and shown["body"] == "该评论已删除"
    assert reply in {item["id"] for item in listed}
    count = client.get(f"{API}/posts/{post['id']}", headers=outsider).json()[
        "comment_count"
    ]
    assert count == 1
    assert client.delete(f"{API}/comments/{reply}", headers=replier).status_code == 204
    assert client.get(url, headers=outsider).json() == []
    assert (
        client.get(f"{API}/posts/{post['id']}", headers=outsider).json()[
            "comment_count"
        ]
        == 0
    )
    # Cannot reply to a deleted comment.
    again = client.post(
        url,
        headers=outsider,
        json={"client_comment_id": str(uuid.uuid4()), "body": "x", "parent_id": top},
    )
    assert again.status_code == 404


def test_comment_with_one_image(
    client: TestClient, db: Session, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))
    _, author = new_user(client, db)
    _, reader = new_user(client, db)
    post = create_post(client, author)
    image = image_bytes()
    reserved = client.post(
        f"{API}/media/uploads",
        headers=reader,
        json={
            "purpose": "COMMENT_IMAGE",
            "filename": "c.png",
            "mime_type": "image/png",
            "size_bytes": len(image),
            "sha256": hashlib.sha256(image).hexdigest(),
        },
    )
    assert reserved.status_code == 201, reserved.text
    media_id = reserved.json()["id"]
    uploaded = client.put(
        f"{API}/media/uploads/{media_id}",
        headers={
            **reader,
            "X-Upload-Token": reserved.json()["upload_token"],
            "Content-Type": "image/png",
        },
        content=image,
    )
    assert uploaded.status_code == 204
    body = {
        "client_comment_id": str(uuid.uuid4()),
        "body": "看图",
        "media_id": media_id,
    }
    made = client.post(f"{API}/posts/{post['id']}/comments", headers=reader, json=body)
    assert made.status_code == 201, made.text
    assert [item["id"] for item in made.json()["media"]] == [media_id]
    # The post's author can open it; the same image cannot be used twice.
    assert client.get(f"{API}/media/{media_id}", headers=author).status_code == 200
    reused = client.post(
        f"{API}/posts/{post['id']}/comments",
        headers=reader,
        json={**body, "client_comment_id": str(uuid.uuid4())},
    )
    assert reused.status_code == 404
    assert (
        client.delete(f"{API}/comments/{made.json()['id']}", headers=reader).status_code
        == 204
    )
    assert client.get(f"{API}/media/{media_id}", headers=author).status_code == 404


def test_post_carries_author_avatar_and_institution(
    client: TestClient, db: Session
) -> None:
    _, author = new_user(client, db)
    public_page(client, author, institution="北京大学")
    post = create_post(client, author)
    assert post["author_institution"] == "北京大学"
    assert "author_avatar_media_id" in post


# 4-5. direct messages ----------------------------------------------------------


def direct_conversation(
    client: TestClient, db: Session
) -> tuple[dict[str, str], dict[str, str], str]:
    requester, recipient, connection = accepted_connection(client, db)
    accepted = client.post(
        f"{API}/connections/{connection['id']}:accept",
        headers={**recipient, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert accepted.status_code == 200
    conversation = client.get(f"{API}/conversations", headers=requester).json()[0]
    return requester, recipient, str(conversation["id"])


def send(
    client: TestClient,
    headers: dict[str, str],
    conversation: str,
    text: str,
    **extra: Any,
) -> dict[str, Any]:
    sent = client.post(
        f"{API}/conversations/{conversation}/messages",
        headers=headers,
        json={"client_message_id": str(uuid.uuid4()), "content": text, **extra},
    )
    assert sent.status_code == 201, sent.text
    return dict(sent.json())


def test_direct_message_reply_and_recall(client: TestClient, db: Session) -> None:
    requester, recipient, conversation = direct_conversation(client, db)
    first = send(client, requester, conversation, "原来的消息" * 20)
    reply = send(client, recipient, conversation, "收到", reply_to_id=first["id"])
    assert reply["reply_to"]["id"] == first["id"]
    assert reply["reply_to"]["preview"] == ("原来的消息" * 20)[:60]
    assert reply["reply_to"]["recalled"] is False and reply["reply_to"]["sender_name"]
    url = f"{API}/conversations/{conversation}/messages"
    # Only the sender recalls, only within 2 minutes.
    assert client.delete(f"{url}/{first['id']}", headers=recipient).status_code == 404
    recalled = client.delete(f"{url}/{first['id']}", headers=requester)
    assert recalled.status_code == 200
    assert recalled.json()["deleted_at"] and recalled.json()["content"] == ""
    listed = {item["id"]: item for item in client.get(url, headers=recipient).json()}
    assert listed[reply["id"]]["reply_to"]["preview"] == "原消息已撤回"
    assert listed[reply["id"]]["reply_to"]["recalled"] is True
    old = send(client, requester, conversation, "旧消息")
    row = db.get(DirectMessage, uuid.UUID(old["id"]))
    assert row is not None
    row.created_at = utc_now() - timedelta(minutes=3)
    db.add(row)
    db.commit()
    late = client.delete(f"{url}/{old['id']}", headers=requester)
    assert late.status_code == 409 and late.json()["code"] == "MESSAGE_RECALL_EXPIRED"
    other = client.post(
        url,
        headers=requester,
        json={
            "client_message_id": str(uuid.uuid4()),
            "content": "x",
            "reply_to_id": str(uuid.uuid4()),
        },
    )
    assert other.status_code == 404


def test_direct_conversation_settings_sync(client: TestClient, db: Session) -> None:
    requester, recipient, conversation = direct_conversation(client, db)
    url = f"{API}/conversations/{conversation}/settings/me"
    assert client.get(url, headers=requester).json()["version"] == 0
    saved = client.patch(
        url,
        headers={**requester, "If-Match": '"0"'},
        json={"pinned": True, "mute_mode": "SILENT"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["version"] == 1 and saved.json()["pinned"] is True
    stale = client.patch(
        url, headers={**requester, "If-Match": '"0"'}, json={"hidden": True}
    )
    assert stale.status_code == 412
    mine = client.get(f"{API}/conversations", headers=requester).json()[0]
    assert mine["my_pinned"] is True and mine["my_mute_mode"] == "SILENT"
    assert mine["my_hidden"] is False
    theirs = client.get(f"{API}/conversations", headers=recipient).json()[0]
    assert theirs["my_pinned"] is False
    _, outsider = new_user(client, db)
    assert client.get(url, headers=outsider).status_code == 404


# 6. matching chats -------------------------------------------------------------


def test_connection_chats_have_peer_title_and_unread(
    client: TestClient, db: Session
) -> None:
    requester, recipient, connection = accepted_connection(client, db)
    assert connection["request_title"] == "完成 Flutter 原型"
    chats = client.get(f"{API}/connection-chats", headers=recipient).json()
    chat = next(item for item in chats if item["id"] == connection["id"])
    assert chat["title"] == "完成 Flutter 原型"
    assert chat["peer_user_id"] == connection["requester_id"]
    assert chat["peer_display_name"]
    assert chat["unread_count"] == 1  # the invitation
    read = client.post(
        f"{API}/connections/{connection['id']}/read-cursor",
        headers=recipient,
        json={"last_read_message_id": connection["id"]},
    )
    assert read.status_code == 200 and read.json()["unread_count"] == 0
    answer = client.post(
        f"{API}/connections/{connection['id']}/messages",
        headers=recipient,
        json={"client_message_id": str(uuid.uuid4()), "body": "在的"},
    )
    assert answer.status_code == 201, answer.text
    detail = client.get(
        f"{API}/connections/{connection['id']}/messages", headers=requester
    ).json()
    assert detail["unread_count"] == 1
    assert detail["peer_user_id"] == connection["recipient_id"]
    marked = client.post(
        f"{API}/connections/{connection['id']}/read-cursor",
        headers=requester,
        json={"last_read_message_id": answer.json()["id"]},
    )
    assert marked.json()["unread_count"] == 0
    # Pointing back at the invitation does not move the cursor backwards.
    back = client.post(
        f"{API}/connections/{connection['id']}/read-cursor",
        headers=requester,
        json={"last_read_message_id": connection["id"]},
    )
    assert back.json()["last_read_message_id"] == answer.json()["id"]
    mine = client.get(f"{API}/connection-chats", headers=requester).json()
    assert (
        next(item for item in mine if item["id"] == connection["id"])["peer_user_id"]
        == connection["recipient_id"]
    )
    listed = client.get(f"{API}/connections", headers=requester).json()
    assert all("request_title" in item for item in listed)
