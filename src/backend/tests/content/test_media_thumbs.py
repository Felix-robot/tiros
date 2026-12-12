import hashlib
import io
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.api.routes import media as media_routes
from app.content.media import media_file_path
from app.core.config import settings
from tests.content.test_content_api import create_post


@pytest.fixture
def media_root(tmp_path: Path) -> Iterator[Path]:
    previous = settings.MEDIA_ROOT
    settings.MEDIA_ROOT = str(tmp_path)
    try:
        yield tmp_path
    finally:
        settings.MEDIA_ROOT = previous


def encode(image: Image.Image, fmt: str) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format=fmt)
    return buffer.getvalue()


def upload(
    client: TestClient,
    headers: dict[str, str],
    payload: bytes,
    mime: str,
    purpose: str = "POST_IMAGE",
    filename: str = "a.png",
) -> str:
    reserved = client.post(
        "/api/v1/media/uploads",
        headers=headers,
        json={
            "purpose": purpose,
            "filename": filename,
            "mime_type": mime,
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        },
    )
    assert reserved.status_code == 201, reserved.text
    media_id = reserved.json()["id"]
    stored = client.put(
        f"/api/v1/media/uploads/{media_id}",
        content=payload,
        headers={
            **headers,
            "Content-Type": mime,
            "X-Upload-Token": reserved.json()["upload_token"],
        },
    )
    assert stored.status_code == 204, stored.text
    return media_id


def decode(content: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(content))
    image.load()
    return image


def test_snap_widths() -> None:
    assert media_routes.snap_thumb_width(1) == 160
    assert media_routes.snap_thumb_width(160) == 160
    assert media_routes.snap_thumb_width(161) == 320
    assert media_routes.snap_thumb_width(700) == 960
    assert media_routes.snap_thumb_width(961) is None


def test_thumbnail_sizes_cache_and_permissions(
    client: TestClient,
    media_root: Path,
    normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    photo = Image.new("RGB", (1200, 900), (200, 40, 40))
    media_id = upload(
        client,
        normal_user_token_headers,
        encode(photo, "JPEG"),
        "image/jpeg",
        filename="p.jpg",
    )
    url = f"/api/v1/media/{media_id}"
    # Unbound media: only the owner, with or without w.
    assert client.get(url, headers=superuser_token_headers).status_code == 404
    assert (
        client.get(url + "?w=160", headers=superuser_token_headers).status_code == 404
    )
    assert not list(
        media_root.rglob("*.w160.*")
    )  # nothing generated for a refused request

    original = client.get(url, headers=normal_user_token_headers)
    assert original.status_code == 200
    for asked, expected in ((160, 160), (200, 320), (480, 480), (900, 960)):
        thumb = client.get(f"{url}?w={asked}", headers=normal_user_token_headers)
        assert thumb.status_code == 200, thumb.text
        assert thumb.headers["content-type"] == media_routes.THUMB_FORMAT[2]
        assert thumb.headers["cache-control"] == "private, max-age=604800"
        assert thumb.headers.get("etag")
        assert len(thumb.content) < len(original.content)
        with decode(thumb.content) as image:
            assert image.size == (expected, expected * 3 // 4)
            assert not image.info.get("exif")
    # Wider than the largest thumbnail: the original.
    assert (
        client.get(f"{url}?w=2000", headers=normal_user_token_headers).content
        == original.content
    )
    assert (
        client.get(f"{url}?w=0", headers=normal_user_token_headers).status_code == 422
    )

    # Cache hit: the file on disk is reused, not re-encoded.
    cached = media_file_path(uuid.UUID(media_id)).with_name(
        f"{uuid.UUID(media_id).hex}.w160.{media_routes.THUMB_FORMAT[1]}"
    )
    assert cached.is_file()
    mtime = cached.stat().st_mtime_ns
    first = client.get(f"{url}?w=160", headers=normal_user_token_headers)
    again = client.get(f"{url}?w=160", headers=normal_user_token_headers)
    assert (
        first.content == again.content
        and first.headers["etag"] == again.headers["etag"]
    )
    assert cached.stat().st_mtime_ns == mtime

    # Bound to a contacts-only post: the stranger is still refused for every width.
    post = create_post(
        client, normal_user_token_headers, body="缩略图", visibility="CONTACTS"
    )
    assert (
        client.post(
            f"/api/v1/posts/{post['id']}/media",
            headers={**normal_user_token_headers, "If-Match": '"1"'},
            json={"media_ids": [media_id]},
        ).status_code
        == 200
    )
    for query in ("", "?w=160", "?w=960", "?w=2000"):
        assert (
            client.get(url + query, headers=superuser_token_headers).status_code == 404
        )
    assert (
        client.get(url + "?w=320", headers=normal_user_token_headers).status_code == 200
    )

    # A public post: the stranger gets the thumbnail as well as the original.
    public = create_post(client, normal_user_token_headers, body="公开缩略图")
    other_id = upload(
        client,
        normal_user_token_headers,
        encode(photo, "JPEG"),
        "image/jpeg",
        filename="q.jpg",
    )
    assert (
        client.post(
            f"/api/v1/posts/{public['id']}/media",
            headers={**normal_user_token_headers, "If-Match": '"1"'},
            json={"media_ids": [other_id]},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/api/v1/media/{other_id}?w=480", headers=superuser_token_headers
        ).status_code
        == 200
    )

    # Discarding media removes its thumbnails too.
    loose_id = upload(
        client,
        normal_user_token_headers,
        encode(photo, "JPEG"),
        "image/jpeg",
        filename="r.jpg",
    )
    assert (
        client.get(
            f"/api/v1/media/{loose_id}?w=160", headers=normal_user_token_headers
        ).status_code
        == 200
    )
    assert list(media_root.rglob(f"{uuid.UUID(loose_id).hex}.w*"))
    assert (
        client.delete(
            f"/api/v1/media/{loose_id}", headers=normal_user_token_headers
        ).status_code
        == 204
    )
    assert not list(media_root.rglob(f"{uuid.UUID(loose_id).hex}*"))


def test_small_image_and_non_images_pass_through(
    client: TestClient,
    media_root: Path,
    normal_user_token_headers: dict[str, str],
) -> None:
    small = encode(Image.new("RGB", (100, 60), (1, 2, 3)), "PNG")
    small_id = upload(client, normal_user_token_headers, small, "image/png")
    original = client.get(
        f"/api/v1/media/{small_id}", headers=normal_user_token_headers
    )
    thumb = client.get(
        f"/api/v1/media/{small_id}?w=160", headers=normal_user_token_headers
    )
    assert (
        thumb.content == original.content
        and thumb.headers["content-type"] == "image/png"
    )

    text = "纯文本附件\n".encode()
    text_id = upload(
        client,
        normal_user_token_headers,
        text,
        "text/plain",
        purpose="MESSAGE_ATTACHMENT",
        filename="note.txt",
    )
    received = client.get(
        f"/api/v1/media/{text_id}?w=160", headers=normal_user_token_headers
    )
    assert received.status_code == 200 and received.content == text
    assert received.headers["content-type"].startswith("text/plain")
    assert not list(media_root.rglob("*.w160.*"))


@pytest.mark.usefixtures("media_root")
def test_transparent_png_keeps_alpha(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
) -> None:
    logo = Image.new("RGBA", (640, 640), (0, 0, 0, 0))
    logo.paste((20, 120, 220, 255), (160, 160, 480, 480))
    media_id = upload(
        client, normal_user_token_headers, encode(logo, "PNG"), "image/png"
    )
    thumb = client.get(
        f"/api/v1/media/{media_id}?w=160", headers=normal_user_token_headers
    )
    assert thumb.status_code == 200
    with decode(thumb.content) as image:
        assert image.size == (160, 160)
        if media_routes.THUMB_FORMAT[0] == "WEBP":
            assert image.mode == "RGBA"
            assert image.getpixel((2, 2))[3] == 0
            assert image.getpixel((80, 80))[3] == 255
        else:
            assert image.getpixel((2, 2)) == (255, 255, 255)


@pytest.mark.usefixtures("media_root")
def test_jpeg_fallback_composites_alpha_on_white(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(media_routes, "THUMB_FORMAT", ("JPEG", "jpg", "image/jpeg"))
    logo = Image.new("RGBA", (640, 640), (0, 0, 0, 0))
    logo.paste((20, 120, 220, 255), (160, 160, 480, 480))
    media_id = upload(
        client, normal_user_token_headers, encode(logo, "PNG"), "image/png"
    )
    thumb = client.get(
        f"/api/v1/media/{media_id}?w=160", headers=normal_user_token_headers
    )
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"
    with decode(thumb.content) as image:
        corner = image.getpixel((2, 2))
        assert all(channel > 245 for channel in corner)  # white, not black
