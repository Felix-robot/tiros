import hashlib
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core.config import settings
from tests.community.test_communities import authenticated_user
from tests.messaging.test_messaging import messaging_fixture


def upload(client: TestClient, headers: dict[str, str], data: bytes,
           mime_type: str = "text/plain", purpose: str = "MESSAGE_ATTACHMENT",
           filename: str = "notes.txt") -> str:
    reserved = client.post("/api/v1/media/uploads", headers=headers, json={
        "filename": filename, "mime_type": mime_type, "purpose": purpose,
        "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
    })
    assert reserved.status_code == 201, reserved.text
    media_id = reserved.json()["id"]
    uploaded = client.put(f"/api/v1/media/uploads/{media_id}", headers={
        **headers, "X-Upload-Token": reserved.json()["upload_token"], "Content-Type": mime_type,
    }, content=data)
    assert uploaded.status_code == 204, uploaded.text
    return media_id


@pytest.mark.usefixtures("v6_features")
def test_group_attachment_binding_and_visibility(client: TestClient, db: Session, tmp_path: Path) -> None:
    old_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        member, sender, outsider, _, room_id = messaging_fixture(client, db)
        note = b"hello from group"
        media_id = upload(client, sender, note)
        url = f"/api/v1/media/{media_id}"
        assert client.get(url, headers=outsider).status_code == 404
        message = client.post(f"/api/v1/rooms/{room_id}/messages", headers=sender,
                              json={"client_message_id": str(uuid.uuid4()), "content": "File"})
        assert message.status_code == 201
        bind = f"/api/v1/messages/{message.json()['id']}/attachments"
        assert client.post(bind, headers=sender, json={"media_ids": [media_id]}).status_code == 428
        assert client.post(bind, headers={**outsider, "If-Match": "1"},
                           json={"media_ids": [media_id]}).status_code == 404
        bound = client.post(bind, headers={**sender, "If-Match": "1"},
                            json={"media_ids": [media_id]})
        assert bound.status_code == 200, bound.text
        assert bound.json()[0]["filename"] == "notes.txt"
        assert client.post(bind, headers=sender, json={"media_ids": [media_id]}).status_code == 200
        assert client.get(url, headers=outsider).status_code == 404
        assert client.get(url, headers=sender).content == note
        assert client.get(url, headers=member).content == note
        assert client.get(url, headers=sender).headers["content-disposition"].startswith("attachment;")
        files_url = f"/api/v1/communities/{message.json()['community_id']}/files"
        assert client.get(files_url, headers=outsider).status_code == 404
        files = client.get(files_url, headers=member)
        assert files.status_code == 200 and [item["id"] for item in files.json()["items"]] == [media_id]
        other_media_id = upload(client, sender, b"second file")
        second_message = client.post(f"/api/v1/rooms/{room_id}/messages", headers=sender,
                                     json={"client_message_id": str(uuid.uuid4()), "content": "Second file"})
        assert second_message.status_code == 201
        assert client.post(f"/api/v1/messages/{second_message.json()['id']}/attachments",
                           headers={**sender, "If-Match": "1"},
                           json={"media_ids": [other_media_id]}).status_code == 200
        page = client.get(files_url, headers=member, params={"limit": 1}).json()
        assert len(page["items"]) == 1 and page["next_cursor"]
        older = client.get(files_url, headers=member, params={"limit": 1, "cursor": page["next_cursor"]}).json()
        assert [item["id"] for item in older["items"]] == [media_id]
        assert older["next_cursor"] is None
        assert client.get(files_url, headers=member, params={"cursor": str(uuid.uuid4())}).status_code == 404
        assert client.delete(url, headers=sender).status_code == 409
        listed = client.get(f"/api/v1/rooms/{room_id}/messages", headers=sender).json()["items"]
        assert next(item for item in listed if item["id"] == message.json()["id"])["attachments"][0]["id"] == media_id
        assert client.post(f"/api/v1/messages/{message.json()['id']}/attachments",
                           headers={**sender, "If-Match": "2"},
                           json={"media_ids": [str(uuid.uuid4())]}).status_code == 409
        assert client.delete(f"/api/v1/messages/{message.json()['id']}", headers=sender).status_code == 200
        assert client.get(url, headers=sender).status_code == 404
        assert [item["id"] for item in client.get(files_url, headers=member).json()["items"]] == [other_media_id]
        after_delete = client.get(f"/api/v1/rooms/{room_id}/messages", headers=sender).json()["items"]
        assert next(item for item in after_delete if item["id"] == message.json()["id"])["attachments"] == []
        sender_user_id = second_message.json()["sender_id"]
        assert client.post("/api/v1/blocks", headers=member,
                           json={"user_id": sender_user_id}).status_code == 204
        assert client.get(files_url, headers=member).json()["items"] == []
        assert client.get(f"/api/v1/media/{other_media_id}", headers=member).status_code == 404
    finally:
        settings.MEDIA_ROOT = old_root


@pytest.mark.usefixtures("v6_features")
def test_direct_attachment_requires_consent_and_block_rechecks(client: TestClient, db: Session, tmp_path: Path) -> None:
    old_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        requester, requester_headers = authenticated_user(client, db)
        recipient, recipient_headers = authenticated_user(client, db)
        _, outsider_headers = authenticated_user(client, db)
        handle = "file" + uuid.uuid4().hex[:12]
        assert client.put("/api/v1/profiles/me/public", headers=recipient_headers, json={
            "handle": handle, "display_name": "Files", "visibility": "PUBLIC",
        }).status_code == 200
        request = client.post("/api/v1/contacts/requests", headers=requester_headers,
                              json={"handle": handle}).json()
        accepted = client.post(f"/api/v1/contacts/{request['id']}:accept",
                               headers={**recipient_headers, "If-Match": "1"}).json()
        conversation = accepted["conversation_id"]
        content = b"private file"
        media_id = upload(client, requester_headers, content)
        message = client.post(f"/api/v1/conversations/{conversation}/messages", headers=requester_headers,
                              json={"client_message_id": str(uuid.uuid4()), "content": "Attachment"})
        assert message.status_code == 201, message.text
        bind = f"/api/v1/messages/{message.json()['id']}/attachments"
        assert client.post(bind, headers={**recipient_headers, "If-Match": "1"},
                           json={"media_ids": [media_id]}).status_code == 404
        assert client.post(bind, headers={**requester_headers, "If-Match": "9"},
                           json={"media_ids": [media_id]}).status_code == 412
        assert client.post(bind, headers={**requester_headers, "If-Match": "1"},
                           json={"media_ids": [media_id]}).status_code == 200
        url = f"/api/v1/media/{media_id}"
        assert client.get(url, headers=recipient_headers).content == content
        assert client.get(url, headers=outsider_headers).status_code == 404
        assert client.get(f"/api/v1/conversations/{conversation}/messages",
                          headers=recipient_headers).json()[0]["attachments"][0]["id"] == media_id
        assert client.post("/api/v1/blocks", headers=recipient_headers,
                           json={"user_id": str(requester.id)}).status_code == 204
        assert client.get(url, headers=recipient_headers).status_code == 404
        assert client.get(url, headers=requester_headers).status_code == 404
        assert requester.id != recipient.id
    finally:
        settings.MEDIA_ROOT = old_root


def test_attachment_file_type_checks(client: TestClient, tmp_path: Path,
                                     normal_user_token_headers: dict[str, str]) -> None:
    old_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        bad = client.post("/api/v1/media/uploads", headers=normal_user_token_headers, json={
            "filename": "x.pdf", "mime_type": "application/pdf", "purpose": "POST_IMAGE",
            "size_bytes": 9, "sha256": hashlib.sha256(b"not a pdf").hexdigest(),
        })
        assert bad.status_code == 422
        reserved = client.post("/api/v1/media/uploads", headers=normal_user_token_headers, json={
            "filename": "x.pdf", "mime_type": "application/pdf", "purpose": "MESSAGE_ATTACHMENT",
            "size_bytes": 9, "sha256": hashlib.sha256(b"not a pdf").hexdigest(),
        })
        assert reserved.status_code == 201
        result = client.put(f"/api/v1/media/uploads/{reserved.json()['id']}", headers={
            **normal_user_token_headers, "X-Upload-Token": reserved.json()["upload_token"],
            "Content-Type": "application/pdf",
        }, content=b"not a pdf")
        assert result.status_code == 415
        active = b"%PDF-1.4\n1 0 obj << /OpenAction 2 0 R >> endobj\n%%EOF"
        reserved_active = client.post("/api/v1/media/uploads", headers=normal_user_token_headers, json={
            "filename": "active.pdf", "mime_type": "application/pdf", "purpose": "MESSAGE_ATTACHMENT",
            "size_bytes": len(active), "sha256": hashlib.sha256(active).hexdigest(),
        })
        assert reserved_active.status_code == 201
        assert client.put(f"/api/v1/media/uploads/{reserved_active.json()['id']}", headers={
            **normal_user_token_headers, "X-Upload-Token": reserved_active.json()["upload_token"],
            "Content-Type": "application/pdf",
        }, content=active).status_code == 415
    finally:
        settings.MEDIA_ROOT = old_root


def test_video_attachment_is_download_only_and_requires_container_header(
    client: TestClient, db: Session, tmp_path: Path,
) -> None:
    old_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        member, sender, outsider, _, room_id = messaging_fixture(client, db)
        mp4 = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isom" + b"\x00" * 16
        media_id = upload(client, sender, mp4, "video/mp4", filename="clip.mp4")
        message = client.post(f"/api/v1/rooms/{room_id}/messages", headers=sender,
                              json={"client_message_id": str(uuid.uuid4()), "content": "Clip"})
        assert message.status_code == 201
        bound = client.post(f"/api/v1/messages/{message.json()['id']}/attachments",
                            headers={**sender, "If-Match": "1"}, json={"media_ids": [media_id]})
        assert bound.status_code == 200
        assert bound.json()[0]["mime_type"] == "video/mp4"
        response = client.get(f"/api/v1/media/{media_id}", headers=member)
        assert response.status_code == 200 and response.content == mp4
        assert response.headers["content-disposition"].startswith("attachment;")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert client.get(f"/api/v1/media/{media_id}", headers=outsider).status_code == 404
        assert client.post("/api/v1/media/uploads", headers=sender, json={
            "filename": "clip.mp4", "mime_type": "video/mp4", "purpose": "POST_IMAGE",
            "size_bytes": len(mp4), "sha256": hashlib.sha256(mp4).hexdigest(),
        }).status_code == 422
        webm = b"\x1a\x45\xdf\xa3\x9f\x42\x82\x84webm" + b"\x00" * 16
        webm_id = upload(client, sender, webm, "video/webm", filename="clip.webm")
        assert client.get(f"/api/v1/media/{webm_id}", headers=sender).content == webm
        invalid = b"<script>not a video</script>"
        reserved = client.post("/api/v1/media/uploads", headers=sender, json={
            "filename": "fake.mp4", "mime_type": "video/mp4", "purpose": "MESSAGE_ATTACHMENT",
            "size_bytes": len(invalid), "sha256": hashlib.sha256(invalid).hexdigest(),
        }).json()
        rejected = client.put(f"/api/v1/media/uploads/{reserved['id']}", headers={
            **sender, "X-Upload-Token": reserved["upload_token"], "Content-Type": "video/mp4",
        }, content=invalid)
        assert rejected.status_code == 415
        assert rejected.json()["code"] == "MEDIA_INVALID_FILE"
    finally:
        settings.MEDIA_ROOT = old_root
