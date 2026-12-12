import hashlib
import io
import uuid
from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
from sqlmodel import Session

from app.agent.models import utc_now
from app.content.media import MediaObject
from app.core.config import settings
from tests.content.test_content_api import create_post


def image_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (30, 100, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def test_profile_avatar_image_visibility_and_purpose(
    client: TestClient, tmp_path: Path,
    normal_user_token_headers: dict[str, str], superuser_token_headers: dict[str, str],
) -> None:
    previous_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        # the shared normal user may already have a page from an earlier test: update it then
        current = client.get("/api/v1/profiles/me/public", headers=normal_user_token_headers)
        page = current.json() if current.status_code == 200 else None
        put_headers = {**normal_user_token_headers,
                       **({"If-Match": str(page["version"])} if page else {})}
        profile = client.put("/api/v1/profiles/me/public", headers=put_headers,
                             json={"handle": "avatar" + uuid.uuid4().hex[:12],
                                   "display_name": "Avatar user", "visibility": "PUBLIC"})
        assert profile.status_code == 200, profile.text
        v0 = profile.json()["version"]
        image = image_bytes()
        reserved = client.post("/api/v1/media/uploads", headers=normal_user_token_headers,
                               json={"purpose": "PROFILE_AVATAR", "filename": "avatar.png",
                                     "mime_type": "image/png", "size_bytes": len(image),
                                     "sha256": hashlib.sha256(image).hexdigest()})
        assert reserved.status_code == 201
        media_id = reserved.json()["id"]
        assert client.put(f"/api/v1/media/uploads/{media_id}",
                          headers={**normal_user_token_headers, "X-Upload-Token": reserved.json()["upload_token"],
                                   "Content-Type": "image/png"}, content=image).status_code == 204
        assert client.get(f"/api/v1/media/{media_id}", headers=superuser_token_headers).status_code == 404
        bound = client.post("/api/v1/profiles/me/public/media", headers={**normal_user_token_headers,
                                                                            "If-Match": str(v0)},
                            json={"role": "AVATAR", "media_id": media_id})
        assert bound.status_code == 200, bound.text
        public = client.get(f"/api/v1/profiles/{profile.json()['handle']}",
                            headers=superuser_token_headers)
        assert public.status_code == 200 and public.json()["avatar_media_id"] == media_id
        assert client.get(f"/api/v1/media/{media_id}", headers=superuser_token_headers).status_code == 200
        assert client.post("/api/v1/profiles/me/public/media", headers={**normal_user_token_headers,
                                                                           "If-Match": str(v0)},
                           json={"role": "COVER", "media_id": media_id}).status_code == 412
        assert client.post("/api/v1/profiles/me/public/media", headers={**normal_user_token_headers,
                                                                           "If-Match": str(v0 + 1)},
                           json={"role": "COVER", "media_id": media_id}).status_code == 404
        assert client.delete(f"/api/v1/media/{media_id}", headers=normal_user_token_headers).status_code == 409
        private = client.put("/api/v1/profiles/me/public", headers={**normal_user_token_headers,
                                                                     "If-Match": str(v0 + 1)},
                             json={"handle": profile.json()["handle"], "display_name": "Avatar user",
                                   "visibility": "PRIVATE"})
        assert private.status_code == 200
        assert client.get(f"/api/v1/media/{media_id}", headers=superuser_token_headers).status_code == 404
        assert client.get(f"/api/v1/media/{media_id}", headers=normal_user_token_headers).status_code == 200
    finally:
        settings.MEDIA_ROOT = previous_root


def test_post_image_upload_binding_and_visibility(
    client: TestClient, db: Session, tmp_path: Path,
    normal_user_token_headers: dict[str, str], superuser_token_headers: dict[str, str],
) -> None:
    previous_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        image = image_bytes()
        reserved = client.post("/api/v1/media/uploads", headers=normal_user_token_headers,
                               json={"filename": "sample.png", "mime_type": "image/png",
                                     "size_bytes": len(image), "sha256": hashlib.sha256(image).hexdigest()})
        assert reserved.status_code == 201, reserved.text
        media_id = reserved.json()["id"]
        token = reserved.json()["upload_token"]
        url = f"/api/v1/media/uploads/{media_id}"
        headers = {**normal_user_token_headers, "Content-Type": "image/png", "X-Upload-Token": token}
        assert client.put(url, headers={**headers, "X-Upload-Token": "wrong"}, content=image).status_code == 403
        assert client.put(url, headers={**superuser_token_headers, "Content-Type": "image/png", "X-Upload-Token": token},
                          content=image).status_code == 404
        assert client.put(url, headers={**headers, "Content-Type": "image/jpeg"}, content=image).status_code == 415
        assert client.put(url, headers=headers, content=image[:-1] + b"x").status_code == 422
        assert client.put(url, headers=headers, content=image).status_code == 204
        assert db.get(MediaObject, uuid.UUID(media_id)) is not None
        download = f"/api/v1/media/{media_id}"
        assert client.get(download, headers=superuser_token_headers).status_code == 404
        post = create_post(client, normal_user_token_headers, body="图片测试", visibility="CONTACTS")
        bind = f"/api/v1/posts/{post['id']}/media"
        assert client.post(bind, headers=normal_user_token_headers,
                           json={"media_ids": [media_id]}).status_code == 428
        assert client.post(bind, headers={**superuser_token_headers, "If-Match": '"1"'},
                           json={"media_ids": [media_id]}).status_code == 404
        bound = client.post(bind, headers={**normal_user_token_headers, "If-Match": '"1"'},
                            json={"media_ids": [media_id]})
        assert bound.status_code == 200, bound.text
        assert client.get(download, headers=superuser_token_headers).status_code == 404
        received = client.get(download, headers=normal_user_token_headers)
        assert received.status_code == 200 and received.headers["content-type"].startswith("image/png")
        with Image.open(io.BytesIO(received.content)) as decoded:
            assert decoded.size == (8, 8)
        assert client.get(f"/api/v1/posts/{post['id']}", headers=normal_user_token_headers).json()["media"][0]["id"] == media_id
        public = create_post(client, normal_user_token_headers, body="另一个公开帖")
        assert client.post(f"/api/v1/posts/{public['id']}/media", headers={**normal_user_token_headers, "If-Match": '"1"'},
                           json={"media_ids": [media_id]}).status_code == 404
        another = client.post("/api/v1/media/uploads", headers=normal_user_token_headers,
                              json={"filename": "public.png", "mime_type": "image/png",
                                    "size_bytes": len(image), "sha256": hashlib.sha256(image).hexdigest()})
        another_id = another.json()["id"]
        assert client.put(f"/api/v1/media/uploads/{another_id}", headers={
            **normal_user_token_headers, "Content-Type": "image/png",
            "X-Upload-Token": another.json()["upload_token"],
        }, content=image).status_code == 204
        assert client.post(f"/api/v1/posts/{public['id']}/media",
                           headers={**normal_user_token_headers, "If-Match": '"1"'},
                           json={"media_ids": [another_id]}).status_code == 200
        assert client.get(f"/api/v1/media/{another_id}", headers=superuser_token_headers).status_code == 200
        assert client.delete(f"/api/v1/media/{another_id}", headers=normal_user_token_headers).status_code == 409
    finally:
        settings.MEDIA_ROOT = previous_root


def test_invalid_image_is_rejected(
    client: TestClient, tmp_path: Path, normal_user_token_headers: dict[str, str],
) -> None:
    previous_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        image = b"not actually an image"
        reserved = client.post("/api/v1/media/uploads", headers=normal_user_token_headers,
                               json={"filename": "false.png", "mime_type": "image/png",
                                     "size_bytes": len(image), "sha256": hashlib.sha256(image).hexdigest()})
        assert reserved.status_code == 201
        response = client.put(f"/api/v1/media/uploads/{reserved.json()['id']}",
                              headers={**normal_user_token_headers, "X-Upload-Token": reserved.json()["upload_token"],
                                       "Content-Type": "image/png"}, content=image)
        assert response.status_code == 415
    finally:
        settings.MEDIA_ROOT = previous_root


def test_large_phone_jpeg_is_accepted_and_shrunk(
    client: TestClient, tmp_path: Path, normal_user_token_headers: dict[str, str],
) -> None:
    """iPhone 15/16 photos are 24 MP (5712 x 4284); they used to be rejected as too many pixels."""
    previous_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        def upload(size: tuple[int, int]) -> tuple[int, str]:
            buffer = io.BytesIO()
            Image.new("RGB", size, (200, 120, 40)).save(buffer, format="JPEG", quality=70)
            data = buffer.getvalue()
            reserved = client.post("/api/v1/media/uploads", headers=normal_user_token_headers,
                                   json={"filename": "IMG_0001.jpg", "mime_type": "image/jpeg", "purpose": "POST_IMAGE",
                                         "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
            assert reserved.status_code == 201
            media_id = reserved.json()["id"]
            response = client.put(f"/api/v1/media/uploads/{media_id}",
                                  headers={**normal_user_token_headers, "X-Upload-Token": reserved.json()["upload_token"],
                                           "Content-Type": "image/jpeg"}, content=data)
            return response.status_code, media_id

        status, media_id = upload((5712, 4284))
        assert status == 204
        stored = client.get(f"/api/v1/media/{media_id}", headers=normal_user_token_headers)
        assert stored.status_code == 200
        with Image.open(io.BytesIO(stored.content)) as image:
            assert max(image.size) == settings.MEDIA_IMAGE_MAX_SIDE
        # far beyond any phone camera: still refused
        assert upload((9000, 6000))[0] == 415
    finally:
        settings.MEDIA_ROOT = previous_root


def test_expired_upload_token_is_rejected(
    client: TestClient, db: Session, tmp_path: Path,
    normal_user_token_headers: dict[str, str],
) -> None:
    previous_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        image = image_bytes()
        reserved = client.post("/api/v1/media/uploads", headers=normal_user_token_headers,
                               json={"filename": "expired.png", "mime_type": "image/png",
                                     "size_bytes": len(image), "sha256": hashlib.sha256(image).hexdigest()})
        assert reserved.status_code == 201
        media = db.get(MediaObject, uuid.UUID(reserved.json()["id"]))
        assert media is not None
        media.expires_at = utc_now() - timedelta(seconds=1)
        db.add(media)
        db.commit()
        result = client.put(f"/api/v1/media/uploads/{media.id}", headers={
            **normal_user_token_headers, "Content-Type": "image/png",
            "X-Upload-Token": reserved.json()["upload_token"],
        }, content=image)
        assert result.status_code == 409
    finally:
        settings.MEDIA_ROOT = previous_root


def test_owner_can_discard_unbound_media(
    client: TestClient, tmp_path: Path, normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    previous_root = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        image = image_bytes()
        reserved = client.post("/api/v1/media/uploads", headers=normal_user_token_headers,
                               json={"filename": "discard.png", "mime_type": "image/png",
                                     "size_bytes": len(image), "sha256": hashlib.sha256(image).hexdigest()})
        assert reserved.status_code == 201
        media_id = reserved.json()["id"]
        assert client.delete(f"/api/v1/media/{media_id}", headers=superuser_token_headers).status_code == 404
        assert client.delete(f"/api/v1/media/{media_id}", headers=normal_user_token_headers).status_code == 204
        assert client.put(f"/api/v1/media/uploads/{media_id}", headers={
            **normal_user_token_headers, "Content-Type": "image/png",
            "X-Upload-Token": reserved.json()["upload_token"],
        }, content=image).status_code == 409
    finally:
        settings.MEDIA_ROOT = previous_root
