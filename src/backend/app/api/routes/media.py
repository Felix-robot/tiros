import hashlib
import hmac
import os
import re
import secrets
import tempfile
import threading
import uuid
import warnings
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from PIL import Image, ImageOps, UnidentifiedImageError, features
from pydantic import field_validator
from sqlalchemy import tuple_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Field, Session, SQLModel, col, func, select
from starlette.concurrency import run_in_threadpool

from app.agent.models import utc_now
from app.api.deps import CurrentUser, SessionDep
from app.community.models import Community
from app.community.policy import active_membership_for, can_read_history
from app.compliance import moderation
from app.content.malware import MalwareDetected, ScannerUnavailable, scan_with_clamd
from app.content.media import (
    MediaObject,
    MessageAttachment,
    PostMedia,
    media_file_path,
    media_thumb_path,
    remove_media_files,
)
from app.content.models import Comment, Post
from app.content.profiles import PublicProfile
from app.content.schemas import MediaPublic
from app.content.service import hidden_author_ids, require_visible_post
from app.core.config import settings
from app.core.security import ServerBusyError
from app.messaging.models import CommunityMessage, DirectMessage
from app.messaging.schemas import (
    CommunityFilePage,
    CommunityFilePublic,
    MessageAttachmentPublic,
)
from app.messaging.service import (
    MessagingError,
    _active_room,
    _conversation_for_participant,
)

router = APIRouter(tags=["media"])
MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024
# A JPEG is decoded at a reduced scale (draft), so phone photos of 24 MP (iPhone 15/16) and
# 48 MP (Pro models) are accepted; other formats stay under settings.MEDIA_IMAGE_MAX_PIXELS.
MAX_IMAGE_PIXELS = 50_000_000
IMAGE_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}
VIDEO_TYPES = {"video/mp4", "video/webm"}
ATTACHMENT_TYPES = set(IMAGE_FORMATS) | VIDEO_TYPES | {"application/pdf", "text/plain"}


class MediaReserve(SQLModel):
    filename: str = Field(min_length=1, max_length=255)
    purpose: Literal["POST_IMAGE", "PROFILE_AVATAR", "PROFILE_COVER", "MESSAGE_ATTACHMENT", "COMMENT_IMAGE"] = "POST_IMAGE"
    mime_type: Literal["image/png", "image/jpeg", "image/webp", "application/pdf", "text/plain", "video/mp4", "video/webm"]
    size_bytes: int = Field(gt=0, le=MAX_ATTACHMENT_BYTES)
    sha256: str = Field(min_length=64, max_length=64)

    @field_validator("sha256")
    @classmethod
    def valid_hash(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise ValueError("SHA-256 must be lowercase hexadecimal")
        return value


class MediaReservation(SQLModel):
    id: uuid.UUID
    upload_token: str
    expires_at: datetime


class PostMediaBind(SQLModel):
    media_ids: list[uuid.UUID] = Field(min_length=1, max_length=4)


class ProfileMediaBind(SQLModel):
    media_id: uuid.UUID
    role: Literal["AVATAR", "COVER"]


class MessageMediaBind(SQLModel):
    media_ids: list[uuid.UUID] = Field(min_length=1, max_length=4)


def media_path(media_id: uuid.UUID) -> Path:
    return media_file_path(media_id)


def valid_video_header(path: Path, mime_type: str) -> bool:
    with path.open("rb") as video:
        header = video.read(4096)
    if mime_type == "video/mp4":
        return (len(header) >= 16 and 16 <= int.from_bytes(header[:4], "big") <= path.stat().st_size
                and header[4:8] == b"ftyp" and header[8:12] in
                {b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V ", b"MSNV"})
    return mime_type == "video/webm" and header.startswith(b"\x1a\x45\xdf\xa3") and b"webm" in header[:256]


@router.post("/media/uploads", response_model=MediaReservation, status_code=status.HTTP_201_CREATED)
def reserve_media(session: SessionDep, current_user: CurrentUser, data: MediaReserve) -> MediaReservation:
    if data.purpose != "MESSAGE_ATTACHMENT" and (
        data.mime_type not in IMAGE_FORMATS or data.size_bytes > MAX_IMAGE_BYTES
    ):
        raise HTTPException(status_code=422, detail={"code": "MEDIA_TYPE_MISMATCH", "message": "Images only, up to 10 MB"})
    expired = session.exec(select(MediaObject).where(
        MediaObject.owner_id == current_user.id,
        MediaObject.status == "RESERVED",
        col(MediaObject.expires_at) < utc_now(),
    )).all()
    for item in expired:
        item.status = "EXPIRED"
        session.add(item)
    if expired:
        session.flush()
    active_count = session.exec(select(func.count()).select_from(MediaObject).where(
        MediaObject.owner_id == current_user.id,
        col(MediaObject.status).in_(["RESERVED", "READY"]),
    )).one()
    if active_count >= 1000:
        raise HTTPException(status_code=429, detail={"code": "MEDIA_QUOTA_EXCEEDED", "message": "Media quota exceeded"})
    reserved_bytes = session.exec(select(func.coalesce(func.sum(MediaObject.size_bytes), 0)).where(
        MediaObject.owner_id == current_user.id,
        col(MediaObject.status).in_(["RESERVED", "READY"]),
    )).one()
    if reserved_bytes + data.size_bytes > 250 * 1024 * 1024:
        raise HTTPException(status_code=429, detail={"code": "MEDIA_QUOTA_EXCEEDED", "message": "Media quota exceeded"})
    token = secrets.token_urlsafe(32)
    media = MediaObject(
        owner_id=current_user.id, purpose=data.purpose,
        filename=data.filename, mime_type=data.mime_type,
        size_bytes=data.size_bytes, sha256=data.sha256,
        upload_token_hash=hashlib.sha256(token.encode()).hexdigest(),
        expires_at=utc_now() + timedelta(minutes=10),
    )
    session.add(media)
    session.commit()
    return MediaReservation(id=media.id, upload_token=token, expires_at=media.expires_at)


_image_slots = threading.BoundedSemaphore(settings.MEDIA_IMAGE_CONCURRENCY)


def reencode_image(raw_path: Path, expected_format: str, root: Path) -> Path:
    """Decode the upload at most MEDIA_IMAGE_MAX_SIDE on the long side, drop
    metadata and re-encode it. Runs in a worker thread, one image at a time.

    JPEG is decoded at a reduced scale (draft); formats that cannot be (PNG,
    WebP, GIF) must stay under MEDIA_IMAGE_MAX_PIXELS. The image is shrunk
    before exif_transpose, convert and the clean copy, so those copies are
    at most 2048 x 2048. Returns the encoded temporary file.
    """
    if not _image_slots.acquire(timeout=settings.MEDIA_IMAGE_WAIT_SECONDS):
        raise ServerBusyError("image processing is saturated")
    try:
        max_side = settings.MEDIA_IMAGE_MAX_SIDE
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(raw_path) as image:
                pixels = image.width * image.height
                if (
                    image.format != expected_format
                    or pixels > MAX_IMAGE_PIXELS
                    or (
                        image.format != "JPEG"
                        and pixels > settings.MEDIA_IMAGE_MAX_PIXELS
                    )
                ):
                    raise ValueError("Invalid image format or dimensions")
                image.verify()
            with Image.open(raw_path) as image:
                if image.format == "JPEG":
                    image.draft("RGB", (max_side, max_side))
                image.thumbnail((max_side, max_side))
                normalized = ImageOps.exif_transpose(image)
                mode = "RGB" if expected_format == "JPEG" else "RGBA"
                clean = Image.new(mode, normalized.size)
                clean.paste(normalized.convert(mode))
                with tempfile.NamedTemporaryFile(dir=root, delete=False) as encoded:
                    encoded_path = Path(encoded.name)
                    try:
                        clean.save(encoded, format=expected_format)
                    except BaseException:
                        encoded_path.unlink(missing_ok=True)
                        raise
        return encoded_path
    finally:
        _image_slots.release()


PDF_ACTIVE_TOKENS = (
    b"/JavaScript",
    b"/JS",
    b"/OpenAction",
    b"/Launch",
    b"/EmbeddedFile",
)
PDF_STREAM = re.compile(rb"(?<!end)stream\r?\n")
PDF_NAME_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})")
PDF_INFLATE_CHUNK = 1024 * 1024
PDF_INFLATE_BUDGET = 32 * 1024 * 1024


def _has_active_token(data: bytes) -> bool:
    # PDF names may spell letters as #xx escapes (/J#61vaScript).
    data = PDF_NAME_ESCAPE.sub(lambda match: bytes([int(match.group(1), 16)]), data)
    return any(token in data for token in PDF_ACTIVE_TOKENS)


def pdf_has_active_content(payload: bytes) -> bool:
    """Look for scripts, auto-run actions, launches and embedded files in the
    raw bytes and inside Flate-compressed streams (PDF 1.5 object streams can
    hide the catalog and its /OpenAction there).

    Image streams are skipped: they cannot hold action dictionaries and are
    the bulk of large PDFs. Other streams are inflated chunk by chunk within
    PDF_INFLATE_BUDGET for the whole file; a file that needs more is refused
    (padding is how a payload would hide past the budget). A stream that does
    not inflate as zlib is not Flate-encoded and is skipped.
    """

    if _has_active_token(payload):
        return True
    budget = PDF_INFLATE_BUDGET
    for match in PDF_STREAM.finditer(payload):
        dictionary_start = max(0, match.start() - 4096)
        obj = payload.rfind(b"obj", dictionary_start, match.start())
        dictionary = payload[obj if obj >= 0 else dictionary_start : match.start()]
        if b"/Image" in PDF_NAME_ESCAPE.sub(
            lambda found: bytes([int(found.group(1), 16)]), dictionary
        ):
            continue
        start = match.end()
        end = payload.find(b"endstream", start)
        pending = payload[start : end if end >= 0 else len(payload)]
        inflater = zlib.decompressobj()
        tail = b""
        try:
            while pending:
                chunk = inflater.decompress(pending, PDF_INFLATE_CHUNK)
                budget -= len(chunk)
                if budget < 0:
                    return True
                if _has_active_token(tail + chunk):
                    return True
                tail = chunk[-64:]
                if inflater.eof or (not chunk and inflater.unconsumed_tail == pending):
                    break
                pending = inflater.unconsumed_tail
        except zlib.error:
            continue
    return False


def check_attachment(raw_path: Path, mime_type: str) -> None:
    """Content checks for non-image attachments; runs in a worker thread."""
    if mime_type in VIDEO_TYPES:
        if not valid_video_header(raw_path, mime_type):
            raise HTTPException(
                status_code=415,
                detail={
                    "code": "MEDIA_INVALID_FILE",
                    "message": "Invalid video container",
                },
            )
    elif mime_type == "application/pdf":
        payload = raw_path.read_bytes()
        if not payload.startswith(b"%PDF-") or b"%%EOF" not in payload[-1024:]:
            raise HTTPException(
                status_code=415,
                detail={"code": "MEDIA_INVALID_FILE", "message": "Invalid PDF"},
            )
        if pdf_has_active_content(payload):
            raise HTTPException(
                status_code=415,
                detail={
                    "code": "MEDIA_INVALID_FILE",
                    "message": "Active PDF content is not supported",
                },
            )
    else:
        try:
            payload = raw_path.read_bytes()
            content = payload.decode("utf-8")
            if "\x00" in content:
                raise ValueError("NUL byte")
        except UnicodeDecodeError, ValueError:
            raise HTTPException(
                status_code=415,
                detail={"code": "MEDIA_INVALID_FILE", "message": "Invalid text file"},
            )


def _claim_upload(
    session: Session, user_id: uuid.UUID, media_id: uuid.UUID, upload_token: str
) -> MediaObject:
    media = session.exec(select(MediaObject).where(MediaObject.id == media_id)).first()
    if media is None or media.owner_id != user_id:
        raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
    if media.status != "RESERVED" or media.expires_at < datetime.now(UTC):
        raise HTTPException(status_code=409, detail={"code": "MEDIA_UPLOAD_EXPIRED", "message": "Upload reservation expired"})
    if not hmac.compare_digest(hashlib.sha256(upload_token.encode()).hexdigest(), media.upload_token_hash):
        raise HTTPException(status_code=403, detail={"code": "MEDIA_TOKEN_INVALID", "message": "Invalid upload token"})
    # Give the pooled connection back while the body streams in: a slow
    # client must not hold a connection (or a row lock) for minutes.
    # _store_upload checks the reservation again under a row lock.
    session.expunge(media)
    session.rollback()
    return media


def _store_upload(session: Session, media_id: uuid.UUID, encoded_path: Path) -> None:
    media = session.exec(select(MediaObject).where(MediaObject.id == media_id).with_for_update()).first()
    if media is None or media.status != "RESERVED":
        raise HTTPException(status_code=409, detail={"code": "MEDIA_UPLOAD_EXPIRED", "message": "Upload reservation expired"})
    target = media_path(media.id)
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(encoded_path, target)
    media.status = "READY"
    media.uploaded_at = utc_now()
    session.add(media)
    session.commit()


@router.put("/media/uploads/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
async def upload_media(
    session: SessionDep,
    current_user: CurrentUser,
    media_id: uuid.UUID,
    request: Request,
    x_upload_token: str = Header(),
) -> Response:
    # Database work and decoding run in worker threads; only the upload
    # stream itself is read on the event loop.
    media = await run_in_threadpool(_claim_upload, session, current_user.id, media_id, x_upload_token)
    if request.headers.get("content-type", "").split(";")[0] != media.mime_type:
        raise HTTPException(status_code=415, detail={"code": "MEDIA_TYPE_MISMATCH", "message": "Media type mismatch"})
    root = Path(settings.MEDIA_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    raw_path: Path | None = None
    encoded_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as raw:
            raw_path = Path(raw.name)
            digest = hashlib.sha256()
            total = 0
            async for chunk in request.stream():
                total += len(chunk)
                if total > MAX_ATTACHMENT_BYTES or total > media.size_bytes:
                    raise HTTPException(status_code=413, detail={"code": "MEDIA_TOO_LARGE", "message": "File exceeds reserved size"})
                digest.update(chunk)
                raw.write(chunk)
        if total != media.size_bytes or digest.hexdigest() != media.sha256:
            raise HTTPException(status_code=422, detail={"code": "MEDIA_HASH_MISMATCH", "message": "File size or hash mismatch"})
        if settings.MEDIA_CLAMD_HOST or settings.MEDIA_CLAMD_SOCKET:
            try:
                await run_in_threadpool(scan_with_clamd, raw_path, settings.MEDIA_CLAMD_HOST,
                                        settings.MEDIA_CLAMD_PORT, settings.MEDIA_CLAMD_SOCKET)
            except MalwareDetected:
                raise HTTPException(status_code=415, detail={"code": "MEDIA_MALWARE_DETECTED", "message": "Malware detected"})
            except ScannerUnavailable:
                raise HTTPException(status_code=503, detail={"code": "MEDIA_SCANNER_UNAVAILABLE", "message": "Media scanner unavailable"})
        if media.mime_type in IMAGE_FORMATS:
            try:
                encoded_path = await run_in_threadpool(
                    reencode_image, raw_path, IMAGE_FORMATS[media.mime_type], root
                )
            except (UnidentifiedImageError, OSError, ValueError,
                    Image.DecompressionBombError, Image.DecompressionBombWarning):
                raise HTTPException(status_code=415, detail={"code": "MEDIA_INVALID_IMAGE", "message": "Invalid image"})
            if encoded_path.stat().st_size > MAX_IMAGE_BYTES:
                raise HTTPException(status_code=413, detail={"code": "MEDIA_TOO_LARGE", "message": "Encoded image exceeds limit"})
        elif media.purpose == "MESSAGE_ATTACHMENT" and media.mime_type in ATTACHMENT_TYPES:
            await run_in_threadpool(check_attachment, raw_path, media.mime_type)
            encoded_path = raw_path
            raw_path = None
        else:
            raise HTTPException(status_code=415, detail={"code": "MEDIA_TYPE_MISMATCH", "message": "Unsupported file type"})
        if media.mime_type in IMAGE_FORMATS and moderation.enabled():
            await run_in_threadpool(moderation.check_image_file, session, encoded_path,
                                    kind=media.purpose.lower(), user_id=current_user.id,
                                    media_id=media.id)
        await run_in_threadpool(_store_upload, session, media.id, encoded_path)
        encoded_path = None
    finally:
        if raw_path is not None:
            raw_path.unlink(missing_ok=True)
        if encoded_path is not None:
            encoded_path.unlink(missing_ok=True)
    return Response(status_code=204)


@router.post("/posts/{post_id}/media", response_model=list[MediaPublic])
def bind_post_media(session: SessionDep, current_user: CurrentUser, post_id: uuid.UUID,
                    data: PostMediaBind, if_match: str | None = Header(default=None)) -> list[MediaPublic]:
    post = require_visible_post(session, current_user, post_id)
    if post.author_id != current_user.id:
        raise HTTPException(status_code=404, detail={"code": "POST_NOT_FOUND", "message": "Post not found"})
    post = session.exec(select(Post).where(Post.id == post_id).with_for_update()
                        .execution_options(populate_existing=True)).one()
    existing = session.exec(select(PostMedia).where(PostMedia.post_id == post_id).order_by(col(PostMedia.position))).all()
    if existing:
        if [item.media_id for item in existing] == data.media_ids:
            replay_media: list[MediaPublic] = []
            for item in existing:
                media = session.get(MediaObject, item.media_id)
                if media is not None:
                    replay_media.append(MediaPublic(id=media.id, mime_type=media.mime_type))
            return replay_media
        raise HTTPException(status_code=409, detail={"code": "POST_MEDIA_ALREADY_BOUND", "message": "Post images are already bound"})
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"})
    if if_match.strip('"') != str(post.version):
        raise HTTPException(status_code=412, detail={"code": "POST_VERSION_MISMATCH", "message": "Post version changed"})
    if len(set(data.media_ids)) != len(data.media_ids):
        raise HTTPException(status_code=400, detail={"code": "MEDIA_DUPLICATE", "message": "Duplicate image"})
    result: list[MediaPublic] = []
    for position, media_id in enumerate(data.media_ids):
        media = session.get(MediaObject, media_id)
        if media is None or media.owner_id != current_user.id or media.purpose != "POST_IMAGE" or media.status != "READY" or session.exec(
            select(PostMedia.id).where(PostMedia.media_id == media_id)
        ).first() is not None:
            raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not available"})
        session.add(PostMedia(post_id=post_id, media_id=media_id, position=position))
        result.append(MediaPublic(id=media.id, mime_type=media.mime_type))
    post.version += 1
    session.add(post)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": "MEDIA_ALREADY_BOUND", "message": "Image already belongs to a post"})
    return result


@router.post("/profiles/me/public/media", response_model=MediaPublic)
def bind_profile_media(session: SessionDep, current_user: CurrentUser,
                       data: ProfileMediaBind, if_match: str | None = Header(default=None)) -> MediaPublic:
    profile = session.exec(select(PublicProfile).where(PublicProfile.user_id == current_user.id)
                           .with_for_update().execution_options(populate_existing=True)).first()
    if profile is None:
        raise HTTPException(status_code=404, detail={"code": "PUBLIC_PROFILE_NOT_FOUND", "message": "Create a profile first"})
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"})
    if if_match.strip('"') != str(profile.version):
        raise HTTPException(status_code=412, detail={"code": "PUBLIC_PROFILE_VERSION_MISMATCH", "message": "Profile version changed"})
    media = session.get(MediaObject, data.media_id)
    expected = "PROFILE_AVATAR" if data.role == "AVATAR" else "PROFILE_COVER"
    if media is None or media.owner_id != current_user.id or media.status != "READY" or media.purpose != expected:
        raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not available"})
    field = "avatar_media_id" if data.role == "AVATAR" else "cover_media_id"
    if getattr(profile, field) != media.id:
        other_profile = session.exec(select(PublicProfile.id).where(
            (PublicProfile.avatar_media_id == media.id) | (PublicProfile.cover_media_id == media.id)
        )).first()
        if other_profile is not None or session.exec(select(PostMedia.id).where(PostMedia.media_id == media.id)).first() is not None:
            raise HTTPException(status_code=409, detail={"code": "MEDIA_ALREADY_BOUND", "message": "Media is already bound"})
        setattr(profile, field, media.id)
        profile.version += 1
        profile.updated_at = utc_now()
        session.add(profile)
        session.commit()
    return MediaPublic(id=media.id, mime_type=media.mime_type)


@router.post("/messages/{message_id}/attachments", response_model=list[MessageAttachmentPublic])
def bind_message_media(session: SessionDep, current_user: CurrentUser, message_id: uuid.UUID,
                       data: MessageMediaBind, if_match: str | None = Header(default=None)) -> list[MessageAttachmentPublic]:
    community_message = session.get(CommunityMessage, message_id)
    direct_message = session.get(DirectMessage, message_id) if community_message is None else None
    if community_message is None and direct_message is None:
        raise HTTPException(status_code=404, detail={"code": "MESSAGE_NOT_FOUND", "message": "Message not found"})
    if community_message is not None:
        if community_message.sender_id != current_user.id or community_message.deleted_at or community_message.moderation_status != "VISIBLE":
            raise HTTPException(status_code=404, detail={"code": "MESSAGE_NOT_FOUND", "message": "Message not found"})
        binding_filter = MessageAttachment.community_message_id == message_id
    else:
        assert direct_message is not None
        if direct_message.sender_id != current_user.id or direct_message.deleted_at:
            raise HTTPException(status_code=404, detail={"code": "MESSAGE_NOT_FOUND", "message": "Message not found"})
        binding_filter = MessageAttachment.direct_message_id == message_id
    try:
        if community_message is not None:
            _, membership = _active_room(session, room_id=community_message.room_id, user_id=current_user.id)
            community = session.get(Community, community_message.community_id)
            if community is None or not can_read_history(community, membership, community_message.created_at):
                raise ValueError("Unavailable message")
            community_message = session.exec(select(CommunityMessage).where(
                CommunityMessage.id == message_id
            ).with_for_update().execution_options(populate_existing=True)).one()
        else:
            assert direct_message is not None
            _conversation_for_participant(session, direct_message.conversation_id, current_user.id)
            direct_message = session.exec(select(DirectMessage).where(
                DirectMessage.id == message_id
            ).with_for_update().execution_options(populate_existing=True)).one()
    except (MessagingError, ValueError):
        raise HTTPException(status_code=404, detail={"code": "MESSAGE_NOT_FOUND", "message": "Message not found"})
    if community_message is not None:
        target: CommunityMessage | DirectMessage = community_message
    else:
        assert direct_message is not None
        target = direct_message
    if target.deleted_at or (community_message is not None and community_message.moderation_status != "VISIBLE"):
        raise HTTPException(status_code=404, detail={"code": "MESSAGE_NOT_FOUND", "message": "Message not found"})
    existing = session.exec(select(MessageAttachment).where(binding_filter).order_by(col(MessageAttachment.position))).all()
    if existing:
        if [item.media_id for item in existing] == data.media_ids:
            return [_attachment_public(session, item) for item in existing]
        raise HTTPException(status_code=409, detail={"code": "MESSAGE_MEDIA_ALREADY_BOUND", "message": "Attachments already bound"})
    if if_match is None:
        raise HTTPException(status_code=428, detail={"code": "IF_MATCH_REQUIRED", "message": "If-Match is required"})
    if if_match.strip('"') != str(target.version):
        raise HTTPException(status_code=412, detail={"code": "MESSAGE_VERSION_MISMATCH", "message": "Message version changed"})
    if len(set(data.media_ids)) != len(data.media_ids):
        raise HTTPException(status_code=400, detail={"code": "MEDIA_DUPLICATE", "message": "Duplicate attachment"})
    result: list[MessageAttachmentPublic] = []
    for position, media_id in enumerate(data.media_ids):
        media = session.get(MediaObject, media_id)
        if media is None or media.owner_id != current_user.id or media.purpose != "MESSAGE_ATTACHMENT" or media.status != "READY" or session.exec(
            select(MessageAttachment.id).where(MessageAttachment.media_id == media_id)
        ).first() is not None:
            raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not available"})
        session.add(MessageAttachment(media_id=media_id, position=position,
                   community_message_id=message_id if community_message else None,
                   direct_message_id=message_id if direct_message else None))
        result.append(MessageAttachmentPublic(id=media.id, filename=media.filename,
                      mime_type=media.mime_type, size_bytes=media.size_bytes))
    target.version += 1
    session.add(target)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail={"code": "MEDIA_ALREADY_BOUND", "message": "Attachment already bound"})
    return result


def _attachment_public(session: SessionDep, binding: MessageAttachment) -> MessageAttachmentPublic:
    media = session.get(MediaObject, binding.media_id)
    assert media is not None
    return MessageAttachmentPublic(id=media.id, filename=media.filename,
                                   mime_type=media.mime_type, size_bytes=media.size_bytes)


@router.get("/communities/{community_id}/files", response_model=CommunityFilePage)
def list_community_files(session: SessionDep, current_user: CurrentUser, community_id: uuid.UUID,
                         cursor: uuid.UUID | None = None,
                         limit: int = Query(default=50, ge=1, le=100)) -> CommunityFilePage:
    if not settings.COMMUNITY_FILES_ENABLED:
        raise HTTPException(status_code=404, detail={"code": "FEATURE_NOT_AVAILABLE", "message": "群文件本期暂未开放"})
    community = session.get(Community, community_id)
    membership = active_membership_for(session, community_id, current_user.id)
    if community is None or community.status != "ACTIVE" or membership is None:
        raise HTTPException(status_code=404, detail={"code": "COMMUNITY_NOT_FOUND", "message": "Community not found"})
    hidden = hidden_author_ids(session, current_user.id)
    statement = select(MessageAttachment).join(
        CommunityMessage, col(MessageAttachment.community_message_id) == col(CommunityMessage.id)
    ).join(MediaObject, col(MessageAttachment.media_id) == col(MediaObject.id)).where(
        CommunityMessage.community_id == community_id,
        col(CommunityMessage.deleted_at).is_(None),
        CommunityMessage.moderation_status == "VISIBLE",
        col(CommunityMessage.sender_id).not_in(hidden),
        MediaObject.status == "READY",
    )
    if not community.history_visible_to_new_members:
        statement = statement.where(col(CommunityMessage.created_at) >= membership.joined_at)
    if cursor is not None:
        anchor = session.exec(statement.where(MessageAttachment.id == cursor)).first()
        if anchor is None:
            raise HTTPException(status_code=404, detail={"code": "FILE_CURSOR_NOT_FOUND", "message": "File cursor not found"})
        statement = statement.where(tuple_(col(MessageAttachment.created_at), col(MessageAttachment.id)) <
                                    (anchor.created_at, anchor.id))
    rows = session.exec(statement.order_by(col(MessageAttachment.created_at).desc(),
                                           col(MessageAttachment.id).desc()).limit(limit + 1)).all()
    files: list[CommunityFilePublic] = []
    for binding in rows[:limit]:
        media = session.get(MediaObject, binding.media_id)
        message = session.get(CommunityMessage, binding.community_message_id)
        assert media is not None and message is not None
        files.append(CommunityFilePublic(id=media.id, filename=media.filename,
                     mime_type=media.mime_type, size_bytes=media.size_bytes,
                     message_id=message.id, room_id=message.room_id, created_at=binding.created_at))
    return CommunityFilePage(items=files, next_cursor=rows[limit - 1].id if len(rows) > limit else None)


THUMB_WIDTHS = (160, 320, 480, 960)
# A thumbnail is at most this many times as tall as it is wide (very tall images
# are narrowed instead), so a thumbnail never holds more than w x 3w pixels.
THUMB_MAX_ASPECT = 3
THUMB_FORMAT = ("WEBP", "webp", "image/webp") if features.check("webp") else ("JPEG", "jpg", "image/jpeg")
MEDIA_HEADERS = {"Cache-Control": "private, max-age=604800", "X-Content-Type-Options": "nosniff"}


def snap_thumb_width(width: int) -> int | None:
    """The smallest allowed thumbnail width >= width; None means the original."""
    return next((allowed for allowed in THUMB_WIDTHS if allowed >= width), None)


def make_thumbnail(source: Path, width: int) -> tuple[Path, str] | None:
    """Return (path, mime type) of a cached thumbnail of source at width,
    creating it on first use; None when the original should be served as is
    (already narrow enough, animated, or not decodable).

    Decoding is bounded like uploads: one image at a time (the upload slot),
    JPEG decoded at a reduced scale, decompression bombs refused. The file is
    written to a temporary name and renamed, so concurrent requests never see
    a partial file. EXIF orientation is applied and metadata dropped.
    """
    media_id = uuid.UUID(hex=source.name)
    fmt, ext, mime = THUMB_FORMAT
    target = media_thumb_path(media_id, width, ext)
    if target.is_file():
        return target, mime
    if not _image_slots.acquire(timeout=settings.MEDIA_IMAGE_WAIT_SECONDS):
        raise ServerBusyError("image processing is saturated")
    try:
        if target.is_file():
            return target, mime
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(source) as image:
                if (getattr(image, "is_animated", False)
                        or image.width * image.height > MAX_IMAGE_PIXELS):
                    return None
                if image.width <= width and image.height <= width * THUMB_MAX_ASPECT:
                    return None
                if image.format == "JPEG":
                    image.draft("RGB", (width, width))
                image = ImageOps.exif_transpose(image)
                image.thumbnail((width, width * THUMB_MAX_ASPECT), Image.Resampling.LANCZOS)
                has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
                if not has_alpha:
                    clean = Image.new("RGB", image.size)
                    clean.paste(image.convert("RGB"))
                elif fmt == "WEBP":
                    clean = Image.new("RGBA", image.size)
                    clean.paste(image.convert("RGBA"))
                else:
                    # JPEG has no alpha: transparent pixels go white, never black.
                    clean = Image.new("RGB", image.size, (255, 255, 255))
                    rgba = image.convert("RGBA")
                    clean.paste(rgba, mask=rgba.getchannel("A"))
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".thumb-", delete=False) as out:
            temp_path = Path(out.name)
            try:
                clean.save(out, format=fmt, quality=80, **({"method": 4} if fmt == "WEBP" else {"optimize": True}))
            except BaseException:
                temp_path.unlink(missing_ok=True)
                raise
        os.replace(temp_path, target)
        return target, mime
    except (UnidentifiedImageError, OSError, ValueError,
            Image.DecompressionBombError, Image.DecompressionBombWarning):
        return None
    finally:
        _image_slots.release()


@router.get("/media/{media_id}", response_class=FileResponse)
def download_media(session: SessionDep, current_user: CurrentUser, media_id: uuid.UUID,
                   w: int | None = Query(default=None, ge=1, le=4096)) -> FileResponse:
    """The file for a media id. `w` asks for an image at most that wide (snapped
    up to THUMB_WIDTHS; wider than the largest means the original); it is
    ignored for anything but still PNG/JPEG/WebP images. The same access
    checks apply either way: they run before any file is touched."""
    media = session.get(MediaObject, media_id)
    if media is None or media.status != "READY":
        raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
    require_media_access(session, current_user, media)
    path = media_path(media.id)
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
    width = snap_thumb_width(w) if w is not None and media.mime_type in IMAGE_FORMATS else None
    thumb = make_thumbnail(path, width) if width is not None else None
    if thumb is not None:
        return FileResponse(thumb[0], media_type=thumb[1], headers=MEDIA_HEADERS)
    return FileResponse(path, media_type=media.mime_type,
                        filename=media.filename if media.mime_type not in IMAGE_FORMATS else None,
                        headers=MEDIA_HEADERS)


def require_media_access(session: Session, current_user: CurrentUser, media: MediaObject) -> None:
    """404 unless current_user may see this (READY) media: the rules of its binding (post, comment,
    message, profile, sticker), or ownership for unbound media."""
    media_id = media.id
    if media.purpose == "STICKER":
        from app.stickers.access import sticker_media_visible

        if not sticker_media_visible(session, current_user.id, media):
            raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
        return
    binding = session.exec(select(PostMedia).where(PostMedia.media_id == media_id)).first()
    comment = session.exec(select(Comment).where(Comment.media_id == media_id)).first()
    message_binding = session.exec(select(MessageAttachment).where(MessageAttachment.media_id == media_id)).first()
    profile = session.exec(select(PublicProfile).where(
        (PublicProfile.avatar_media_id == media_id) | (PublicProfile.cover_media_id == media_id)
    )).first()
    if profile is not None:
        if profile.user_id != current_user.id and (
            profile.visibility != "PUBLIC" or profile.user_id in hidden_author_ids(session, current_user.id)
        ):
            raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
    elif message_binding is not None:
        try:
            if message_binding.community_message_id:
                message = session.get(CommunityMessage, message_binding.community_message_id)
                if message is None or message.deleted_at or message.moderation_status != "VISIBLE":
                    raise ValueError("Unavailable message")
                _, membership = _active_room(session, room_id=message.room_id, user_id=current_user.id)
                community = session.get(Community, message.community_id)
                if community is None or not can_read_history(community, membership, message.created_at):
                    raise ValueError("History unavailable")
                if message.sender_id in hidden_author_ids(session, current_user.id):
                    raise ValueError("Blocked sender")
            else:
                direct = session.get(DirectMessage, message_binding.direct_message_id)
                if direct is None or direct.deleted_at:
                    raise ValueError("Unavailable message")
                _conversation_for_participant(session, direct.conversation_id, current_user.id)
        except (MessagingError, ValueError):
            raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
    elif comment is not None:
        if comment.status != "PUBLISHED" or comment.author_id in hidden_author_ids(session, current_user.id):
            raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
        require_visible_post(session, current_user, comment.post_id)
    elif binding is None:
        if media.owner_id != current_user.id:
            raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
    else:
        require_visible_post(session, current_user, binding.post_id)


@router.delete("/media/{media_id}", status_code=status.HTTP_204_NO_CONTENT)
def discard_media(session: SessionDep, current_user: CurrentUser,
                  media_id: uuid.UUID) -> Response:
    media = session.exec(select(MediaObject).where(MediaObject.id == media_id).with_for_update()).first()
    if media is None or media.owner_id != current_user.id:
        raise HTTPException(status_code=404, detail={"code": "MEDIA_NOT_FOUND", "message": "Media not found"})
    if media.purpose == "STICKER":  # removed through DELETE /stickers/me/{id}
        raise HTTPException(status_code=409, detail={"code": "MEDIA_BOUND", "message": "Bound media cannot be discarded"})
    if session.exec(select(PostMedia.id).where(PostMedia.media_id == media_id)).first() is not None:
        raise HTTPException(status_code=409, detail={"code": "MEDIA_BOUND", "message": "Bound media cannot be discarded"})
    if session.exec(select(MessageAttachment.id).where(MessageAttachment.media_id == media_id)).first() is not None:
        raise HTTPException(status_code=409, detail={"code": "MEDIA_BOUND", "message": "Bound media cannot be discarded"})
    if session.exec(select(PublicProfile.id).where(
        (PublicProfile.avatar_media_id == media_id) | (PublicProfile.cover_media_id == media_id)
    )).first() is not None:
        raise HTTPException(status_code=409, detail={"code": "MEDIA_BOUND", "message": "Bound media cannot be discarded"})
    if media.status != "DELETED":
        media.status = "DELETED"
        session.add(media)
        session.commit()
        remove_media_files(media.id)
    return Response(status_code=204)
