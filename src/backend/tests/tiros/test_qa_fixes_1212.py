"""Production QA 12-12: peer avatars in contacts and conversations, no 404 for
a new account's own page, Tiro reads the user's own public page, search post
titles on one line."""

import uuid
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import utc_now
from app.agent.schemas import EmptyArgs
from app.agent.tools import GetMyProfileTool, ToolContext
from app.content.media import MediaObject
from app.content.profiles import PublicProfile
from app.core.config import settings
from tests.community.test_communities import authenticated_user
from tests.content.test_content_api import create_post

API = settings.API_V1_STR


def _page(
    client: TestClient, headers: dict[str, str], handle: str, name: str, **extra: object
) -> None:
    made = client.put(
        f"{API}/profiles/me/public",
        headers=headers,
        json={
            "handle": handle,
            "display_name": name,
            "visibility": "PUBLIC",
            "search_visible": True,
            **extra,
        },
    )
    assert made.status_code == 200, made.text


def _avatar(db: Session, user_id: uuid.UUID) -> uuid.UUID:
    media = MediaObject(
        owner_id=user_id,
        purpose="AVATAR",
        filename="a.jpg",
        mime_type="image/jpeg",
        size_bytes=1,
        sha256="0" * 64,
        upload_token_hash="0" * 64,
        expires_at=utc_now() + timedelta(days=1),
        status="READY",
    )
    db.add(media)
    page = db.exec(select(PublicProfile).where(PublicProfile.user_id == user_id)).one()
    page.avatar_media_id = media.id
    db.add(page)
    db.commit()
    return media.id


def test_contacts_and_conversations_carry_peer_avatar(
    client: TestClient, db: Session
) -> None:
    _, a = authenticated_user(client, db)
    b_user, b = authenticated_user(client, db)
    empty = client.get(f"{API}/profiles/me/public", headers=a)
    assert empty.status_code == 200 and empty.json() is None
    tag = uuid.uuid4().hex[:8]
    _page(client, a, f"qa{tag}", f"甲{tag}")
    _page(client, b, f"qb{tag}", f"乙{tag}")
    avatar = _avatar(db, b_user.id)
    assert (
        client.post(
            f"{API}/contacts/requests", headers=a, json={"handle": f"qb{tag}"}
        ).status_code
        == 201
    )
    incoming = client.get(f"{API}/contacts", headers=b).json()[0]
    assert (
        client.post(
            f"{API}/contacts/{incoming['id']}:accept",
            headers={**b, "If-Match": str(incoming["version"])},
        ).status_code
        == 200
    )
    contact = client.get(f"{API}/contacts", headers=a).json()[0]
    assert contact["avatar_media_id"] == str(avatar)
    assert client.get(f"{API}/contacts", headers=b).json()[0]["avatar_media_id"] is None
    conversation = next(
        c
        for c in client.get(f"{API}/conversations", headers=a).json()
        if c["id"] == contact["conversation_id"]
    )
    assert conversation["peer_id"] == str(b_user.id)
    assert conversation["peer_name"] == f"乙{tag}"
    assert conversation["avatar_media_id"] == str(avatar)


def test_my_profile_tool_reads_my_public_page(client: TestClient, db: Session) -> None:
    user, headers = authenticated_user(client, db)
    _page(
        client,
        headers,
        f"qp{uuid.uuid4().hex[:8]}",
        "晓鸣qa",
        headline="想找羽毛球搭子",
        bio="大二，计算机",
        institution="华中科技大学",
    )
    result = GetMyProfileTool().execute(
        ToolContext(
            session=db,
            user_id=user.id,
            agent_session_id=uuid.uuid4(),
            run_id=uuid.uuid4(),
        ),
        EmptyArgs(),
    )
    page = result.data["public_page"]
    assert page["name"] == "晓鸣qa" and page["headline"] == "想找羽毛球搭子"
    assert page["bio"] == "大二，计算机" and page["school"] == "华中科技大学"
    assert "想找羽毛球搭子" in result.model_visible_summary


def test_search_post_title_is_one_line(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    word = f"qt{uuid.uuid4().hex[:8]}"
    create_post(client, headers, body=f"第一行 {word}\n\n第二行\t  第三行")
    found = client.get(
        f"{API}/search", headers=headers, params={"q": word, "category": "POSTS"}
    )
    assert found.status_code == 200, found.text
    titles = [item["title"] for item in found.json()["items"]]
    assert titles == [f"第一行 {word} 第二行 第三行"]
