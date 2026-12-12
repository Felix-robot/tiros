"""Stickers: saved stickers API, uploads (pictures and videos), sticker / big-emoji messages, who can load them."""

import io
import re
import shutil
import subprocess
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlmodel import Session

from app.core.config import settings
from app.stickers import builtin
from app.stickers.messages import big_emoji_count
from tests.api.test_v9_backend import direct_conversation
from tests.community.test_communities import authenticated_user
from tests.content.test_message_attachments import upload as upload_media
from tests.messaging.test_messaging import messaging_fixture

API = settings.API_V1_STR
FRONTEND = Path(__file__).resolve().parents[3] / "frontend/src/tiros/stickers"


@pytest.fixture(autouse=True)
def media_root(tmp_path: Path) -> Iterator[Path]:
    previous = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        yield tmp_path
    finally:
        settings.MEDIA_ROOT = previous


def gif_bytes(frames: int = 4, size: int = 400) -> bytes:
    images = [Image.new("RGBA", (size, size // 2), (40 * i, 120, 200, 255 if i % 2 else 0)) for i in range(frames)]
    buffer = io.BytesIO()
    images[0].save(buffer, format="GIF", save_all=True, append_images=images[1:], duration=80, loop=0)
    return buffer.getvalue()


def png_bytes(size: int = 64) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGBA", (size, size), (255, 0, 0, 128)).save(buffer, format="PNG")
    return buffer.getvalue()


def upload_sticker(client: TestClient, headers: dict[str, str], data: bytes, mime: str):
    return client.post(f"{API}/stickers/me/upload", headers={**headers, "Content-Type": mime}, content=data)


def group_send(client: TestClient, headers: dict[str, str], room_id: str, content: str, content_json: dict):
    return client.post(f"{API}/rooms/{room_id}/messages", headers=headers,
                       json={"client_message_id": str(uuid.uuid4()), "content": content,
                             "content_json": content_json})


def test_upload_list_reorder_delete(client: TestClient, db: Session) -> None:
    _, me = authenticated_user(client, db)
    _, other = authenticated_user(client, db)
    first = upload_sticker(client, me, gif_bytes(), "image/gif")
    assert first.status_code == 201, first.text
    body = first.json()["sticker"]
    assert body["mime_type"] == "image/webp" and body["mine"] is True
    picture = client.get(f"{API}/media/{body['media_id']}", headers=me)
    assert picture.status_code == 200
    with Image.open(io.BytesIO(picture.content)) as image:
        assert image.format == "WEBP" and max(image.size) <= 240
        assert getattr(image, "n_frames", 1) > 1
        assert image.convert("RGBA").getpixel((5, 5))[3] == 0  # transparency kept
    # a sticker nobody was sent is private to its owner
    assert client.get(f"{API}/media/{body['media_id']}", headers=other).status_code == 404
    second = upload_sticker(client, me, png_bytes(), "image/png").json()["sticker"]
    listed_response = client.get(f"{API}/stickers/me", headers=me)
    assert listed_response.headers["X-Sticker-Limit"] == str(settings.STICKER_MAX_PER_USER)
    listed = listed_response.json()
    assert [item["id"] for item in listed] == [second["id"], body["id"]]  # newest first
    reordered = client.put(f"{API}/stickers/me/order", headers=me,
                           json={"sticker_ids": [body["id"], second["id"]]})
    assert reordered.status_code == 200 and [i["id"] for i in reordered.json()] == [body["id"], second["id"]]
    assert client.put(f"{API}/stickers/me/order", headers=me, json={"sticker_ids": [body["id"]]}).status_code == 409
    assert client.delete(f"{API}/stickers/me/{body['id']}", headers=other).status_code == 404
    assert client.delete(f"{API}/media/{body['media_id']}", headers=me).status_code == 409
    assert client.delete(f"{API}/stickers/me/{body['id']}", headers=me).status_code == 204
    assert client.get(f"{API}/media/{body['media_id']}", headers=me).status_code == 404
    assert [i["id"] for i in client.get(f"{API}/stickers/me", headers=me).json()] == [second["id"]]


def test_upload_rejects_bad_files_and_limits(client: TestClient, db: Session,
                                             monkeypatch: pytest.MonkeyPatch) -> None:
    _, me = authenticated_user(client, db)
    assert upload_sticker(client, me, b"hello", "text/plain").status_code == 415
    assert upload_sticker(client, me, b"not a gif", "image/gif").status_code == 415
    assert upload_sticker(client, me, png_bytes(), "image/gif").status_code == 415  # type mismatch
    big = b"\x00" * (2 * 1024 * 1024 + 1)
    assert upload_sticker(client, me, big, "image/png").status_code == 413
    assert upload_sticker(client, me, b"\x00" * 64, "video/mp4").status_code == 415  # not a video container
    monkeypatch.setattr(settings, "STICKER_MAX_PER_USER", 1)
    assert upload_sticker(client, me, png_bytes(), "image/png").status_code == 201
    limited = upload_sticker(client, me, png_bytes(), "image/png")
    assert limited.status_code == 409 and limited.json()["code"] == "STICKER_LIMIT"


def test_group_sticker_message_and_visibility(client: TestClient, db: Session) -> None:
    owner, member, outsider, _, room_id = messaging_fixture(client, db)
    sticker = upload_sticker(client, owner, gif_bytes(), "image/gif").json()["sticker"]
    media_url = f"{API}/media/{sticker['media_id']}"
    assert client.get(media_url, headers=member).status_code == 404
    # someone else cannot send my sticker until they save it
    payload = {"type": "sticker", "media_id": sticker["media_id"]}
    assert group_send(client, member, room_id, "[贴纸]", payload).status_code == 404
    sent = group_send(client, owner, room_id, "[贴纸]", payload)
    assert sent.status_code == 201, sent.text
    assert sent.json()["content_json"] == payload
    assert client.get(media_url, headers=member).status_code == 200
    assert client.get(media_url, headers=outsider).status_code == 404
    # sticker messages cannot be edited into text
    edit = client.patch(f"{API}/messages/{sent.json()['id']}", headers=owner,
                        json={"content": "changed", "expected_version": 1})
    assert edit.status_code == 409
    # the member saves it (same media), and can now send it too
    saved = client.post(f"{API}/stickers/me", headers=member, json={"media_id": sticker["media_id"]})
    assert saved.status_code == 201 and saved.json()["media_id"] == sticker["media_id"]
    assert saved.json()["mine"] is False
    assert client.post(f"{API}/stickers/me", headers=member,
                       json={"media_id": sticker["media_id"]}).status_code == 409
    assert client.post(f"{API}/stickers/me", headers=outsider,
                       json={"media_id": sticker["media_id"]}).status_code == 404
    assert group_send(client, member, room_id, "[贴纸]", payload).status_code == 201
    # the owner removing it from their list keeps the picture for the messages and the member
    assert client.delete(f"{API}/stickers/me/{sticker['id']}", headers=owner).status_code == 204
    assert client.get(media_url, headers=member).status_code == 200
    # deleting the message hides the picture from members who only saw it there
    assert client.delete(f"{API}/messages/{sent.json()['id']}", headers=owner).status_code == 200


def test_builtin_and_big_emoji_messages(client: TestClient, db: Session) -> None:
    owner, _, _, _, room_id = messaging_fixture(client, db)
    ok = group_send(client, owner, room_id, "[收到]", {"type": "sticker", "pack": "tiro", "id": "ok"})
    assert ok.status_code == 201, ok.text
    assert group_send(client, owner, room_id, "[x]", {"type": "sticker", "pack": "tiro", "id": "nope"}).status_code == 422
    assert group_send(client, owner, room_id, "[x]", {"type": "sticker", "pack": "tiro", "id": "ok",
                                                      "media_id": str(uuid.uuid4())}).status_code == 422
    assert group_send(client, owner, room_id, "x" * 40, {"type": "sticker", "pack": "tiro",
                                                         "id": "ok"}).status_code == 422
    assert group_send(client, owner, room_id, "😂👍", {"type": "big_emoji"}).status_code == 201
    assert group_send(client, owner, room_id, "[捂脸]", {"type": "big_emoji"}).status_code == 422
    assert group_send(client, owner, room_id, "[笑]", {"type": "sticker", "pack": "face",
                                                      "id": "smile"}).status_code == 422
    assert group_send(client, owner, room_id, "好的😂", {"type": "big_emoji"}).status_code == 422
    assert group_send(client, owner, room_id, "😂😂😂😂", {"type": "big_emoji"}).status_code == 422
    # messages without sticker json are unchanged
    plain = group_send(client, owner, room_id, "普通消息", {})
    assert plain.status_code == 201 and plain.json()["content_json"] == {}


def test_direct_sticker_message(client: TestClient, db: Session) -> None:
    requester, recipient, conversation = direct_conversation(client, db)
    _, outsider = authenticated_user(client, db)
    sticker = upload_sticker(client, requester, png_bytes(), "image/png").json()["sticker"]
    url = f"{API}/conversations/{conversation}/messages"
    payload = {"type": "sticker", "media_id": sticker["media_id"]}
    sent = client.post(url, headers=requester, json={"client_message_id": str(uuid.uuid4()),
                                                     "content": "[贴纸]", "content_json": payload})
    assert sent.status_code == 201, sent.text
    assert sent.json()["content_json"] == payload
    media_url = f"{API}/media/{sticker['media_id']}"
    assert client.get(media_url, headers=recipient).status_code == 200
    assert client.get(media_url, headers=outsider).status_code == 404
    face = client.post(url, headers=recipient, json={"client_message_id": str(uuid.uuid4()), "content": "[哈哈哈]",
                                                     "content_json": {"type": "sticker", "pack": "tiro",
                                                                      "id": "lol"}})
    assert face.status_code == 201
    bad = client.post(url, headers=recipient, json={"client_message_id": str(uuid.uuid4()), "content": "hi",
                                                    "content_json": {"type": "big_emoji"}})
    assert bad.status_code == 422
    plain = client.post(url, headers=recipient, json={"client_message_id": str(uuid.uuid4()), "content": "hi"})
    assert plain.status_code == 201 and plain.json()["content_json"] is None


@pytest.mark.usefixtures("v6_features")
def test_favorite_chat_image_makes_own_copy(client: TestClient, db: Session) -> None:
    owner, member, outsider, _, room_id = messaging_fixture(client, db)
    buffer = io.BytesIO()
    Image.new("RGB", (800, 600), (10, 200, 30)).save(buffer, format="JPEG")
    image_id = upload_media(client, owner, buffer.getvalue(), "image/jpeg", filename="p.jpg")
    message = client.post(f"{API}/rooms/{room_id}/messages", headers=owner,
                          json={"client_message_id": str(uuid.uuid4()), "content": "pic"})
    bound = client.post(f"{API}/messages/{message.json()['id']}/attachments", headers={**owner, "If-Match": "1"},
                        json={"media_ids": [image_id]})
    assert bound.status_code == 200, bound.text
    assert client.post(f"{API}/stickers/me", headers=outsider, json={"media_id": image_id}).status_code == 404
    saved = client.post(f"{API}/stickers/me", headers=member, json={"media_id": image_id})
    assert saved.status_code == 201, saved.text
    assert saved.json()["media_id"] != image_id and saved.json()["mine"] is True
    with Image.open(io.BytesIO(client.get(f"{API}/media/{saved.json()['media_id']}", headers=member).content)) as im:
        assert im.format == "WEBP" and im.size == (240, 180)


def tiny_video(path: Path, seconds: float) -> bytes:
    subprocess.run([settings.STICKER_FFMPEG, "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc=size=320x240:rate=25:duration={seconds}", "-pix_fmt", "yuv420p",
                    "-c:v", "libx264", "-movflags", "+faststart", str(path)], check=True, timeout=60)
    return path.read_bytes()


@pytest.mark.skipif(shutil.which(settings.STICKER_FFMPEG) is None, reason="ffmpeg not installed")
def test_video_becomes_animated_sticker(client: TestClient, db: Session, tmp_path: Path) -> None:
    _, me = authenticated_user(client, db)
    short = upload_sticker(client, me, tiny_video(tmp_path / "a.mp4", 1), "video/mp4")
    assert short.status_code == 201, short.text
    assert short.json()["notice"] is None
    with Image.open(io.BytesIO(client.get(f"{API}/media/{short.json()['sticker']['media_id']}",
                                          headers=me).content)) as image:
        assert image.size == (240, 180) and 10 <= image.n_frames <= 13
    long = upload_sticker(client, me, tiny_video(tmp_path / "b.mp4", 5), "video/mp4")
    assert long.status_code == 201, long.text
    assert "前 3 秒" in long.json()["notice"]
    with Image.open(io.BytesIO(client.get(f"{API}/media/{long.json()['sticker']['media_id']}",
                                          headers=me).content)) as image:
        assert image.n_frames == 36
    leftovers = list(Path(settings.MEDIA_ROOT).glob(".sticker*"))
    assert leftovers == []


def test_big_emoji_count() -> None:
    assert big_emoji_count("👍") == 1
    assert big_emoji_count("👍🏻 ❤️") == 2
    assert big_emoji_count("👨‍👩‍👧") == 1
    assert big_emoji_count("🇨🇳") == 1
    assert big_emoji_count("[微笑]") is None
    assert big_emoji_count("ok👍") is None
    assert big_emoji_count("") is None


def test_builtin_tables_match_frontend() -> None:
    def pairs(name: str) -> list[tuple[str, ...]]:
        text = (FRONTEND / name).read_text(encoding="utf-8")
        return [tuple(m) for m in re.findall(r'\["([^"]+)", "([^"]+)"(?:, "[^"]+")?\]', text)]

    assert dict(pairs("tiroData.ts")) == builtin.TIRO
    assert {cp for cp, _ in pairs("emojiData.ts")} == builtin.EMOJI


def new_post(client: TestClient, headers: dict[str, str], body: str, content_json: dict | None = None,
             visibility: str = "PUBLIC"):
    return client.post(f"{API}/posts", headers=headers, json={
        "client_post_id": str(uuid.uuid4()), "body": body, "visibility": visibility, "content_json": content_json})


def test_post_stickers(client: TestClient, db: Session) -> None:
    _, author = authenticated_user(client, db)
    _, reader = authenticated_user(client, db)
    sticker = upload_sticker(client, author, png_bytes(), "image/png").json()["sticker"]
    stickers = {"stickers": [{"type": "sticker", "pack": "tiro", "id": "yay"},
                             {"type": "sticker", "media_id": sticker["media_id"]}]}
    made = new_post(client, author, "", stickers)
    assert made.status_code == 201, made.text
    assert made.json()["body"] == "" and made.json()["content_json"] == stickers
    got = client.get(f"{API}/posts/{made.json()['id']}", headers=reader)
    assert got.status_code == 200 and got.json()["content_json"] == stickers
    # whoever can see the post can load the user sticker
    assert client.get(f"{API}/media/{sticker['media_id']}", headers=reader).status_code == 200
    # a post only its author sees does not open the picture to others
    _, other_author = authenticated_user(client, db)
    private = upload_sticker(client, other_author, png_bytes(48), "image/png").json()["sticker"]
    assert new_post(client, other_author, "自己看", {"stickers": [{"type": "sticker", "media_id": private["media_id"]}]},
                    visibility="SELF").status_code == 201
    assert client.get(f"{API}/media/{private['media_id']}", headers=reader).status_code == 404
    # someone else's sticker the author never saved, unknown ids, too many, nothing at all
    assert new_post(client, reader, "x", {"stickers": [{"type": "sticker", "media_id": private["media_id"]}]}
                    ).json()["code"] == "STICKER_NOT_FOUND"
    assert new_post(client, author, "x", {"stickers": [{"type": "sticker", "pack": "tiro", "id": "nope"}]}
                    ).status_code == 422
    five = {"stickers": [{"type": "sticker", "pack": "tiro", "id": "ok"}] * 5}
    assert new_post(client, author, "x", five).status_code == 422
    assert new_post(client, author, "   ").status_code == 422
    assert new_post(client, author, "", {"stickers": []}).status_code == 422
    plain = new_post(client, author, "普通帖子")
    assert plain.status_code == 201 and plain.json()["content_json"] is None
    # deleting a saved sticker keeps the picture while a post shows it
    assert client.delete(f"{API}/stickers/me/{sticker['id']}", headers=author).status_code == 204
    assert client.get(f"{API}/media/{sticker['media_id']}", headers=reader).status_code == 200


def test_comment_stickers(client: TestClient, db: Session) -> None:
    _, author = authenticated_user(client, db)
    _, reader = authenticated_user(client, db)
    post_id = new_post(client, author, "帖子").json()["id"]
    url = f"{API}/posts/{post_id}/comments"

    def comment(headers: dict[str, str], body: str, content_json: dict | None):
        return client.post(url, headers=headers, json={"client_comment_id": str(uuid.uuid4()), "body": body,
                                                       "content_json": content_json})

    tiro = comment(reader, "[好耶]", {"type": "sticker", "pack": "tiro", "id": "yay"})
    assert tiro.status_code == 201, tiro.text
    assert tiro.json()["content_json"] == {"type": "sticker", "pack": "tiro", "id": "yay"}
    sticker = upload_sticker(client, reader, png_bytes(), "image/png").json()["sticker"]
    mine = comment(reader, "[贴纸]", {"type": "sticker", "media_id": sticker["media_id"]})
    assert mine.status_code == 201, mine.text
    assert client.get(f"{API}/media/{sticker['media_id']}", headers=author).status_code == 200
    assert comment(reader, "😂👍", {"type": "big_emoji"}).status_code == 201
    assert comment(reader, "好的😂", {"type": "big_emoji"}).json()["code"] == "BIG_EMOJI_INVALID"
    assert comment(reader, "x", {"type": "share"}).status_code == 422
    listed = client.get(url, headers=author).json()
    assert [c["content_json"]["type"] for c in listed] == ["sticker", "sticker", "big_emoji"]
    # a deleted comment no longer opens the picture to others
    assert client.delete(f"{API}/comments/{mine.json()['id']}", headers=reader).status_code in (200, 204)
    assert client.get(f"{API}/media/{sticker['media_id']}", headers=author).status_code == 404
