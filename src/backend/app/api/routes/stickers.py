"""A user's saved stickers (收藏): list, save from a message, upload (picture or short video), delete, reorder.

Sticker media are MediaObject rows with purpose STICKER (WebP, <= 240 px); who may load them is in
app/stickers/access.py. Built-in packs need no API: their pictures ship with the frontend.
"""

import hashlib
import os
import secrets
import tempfile
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select
from starlette.concurrency import run_in_threadpool

from app.agent.models import utc_now
from app.api.deps import CurrentUser, SessionDep
from app.api.routes.media import IMAGE_FORMATS, media_path, require_media_access
from app.content.malware import MalwareDetected, ScannerUnavailable, scan_with_clamd
from app.content.media import MediaObject, remove_media_files
from app.core.config import settings
from app.stickers.content import has_content_refs
from app.stickers.convert import (
    IMAGE_TYPES,
    MAX_IMAGE_UPLOAD,
    MAX_VIDEO_UPLOAD,
    VIDEO_TYPES,
    StickerError,
    image_to_sticker,
    video_to_sticker,
)
from app.stickers.models import MessageSticker, UserSticker

router = APIRouter(prefix="/stickers", tags=["stickers"])


class StickerPublic(BaseModel):
    id: uuid.UUID
    media_id: uuid.UUID
    position: int
    mime_type: str
    size_bytes: int
    # yours: you uploaded it (deleting it may delete the picture); otherwise saved from a message
    mine: bool
    created_at: datetime


class StickerUploadResult(BaseModel):
    sticker: StickerPublic
    # a short Chinese note for the person, e.g. the video was cut to its first seconds
    notice: str | None = None


class StickerFavorite(BaseModel):
    media_id: uuid.UUID


class StickerOrder(BaseModel):
    sticker_ids: list[uuid.UUID] = Field(max_length=1000)


def _err(code: str, message: str, status_code: int) -> HTTPException:
    return HTTPException(status_code=status_code, detail={"code": code, "message": message})


def _public(session: Session, item: UserSticker, user_id: uuid.UUID) -> StickerPublic:
    media = session.get(MediaObject, item.media_id)
    assert media is not None
    return StickerPublic(id=item.id, media_id=item.media_id, position=item.position, mime_type=media.mime_type,
                         size_bytes=media.size_bytes, mine=media.owner_id == user_id, created_at=item.created_at)


def _check_room(session: Session, user_id: uuid.UUID) -> None:
    count = session.exec(select(func.count()).select_from(UserSticker).where(UserSticker.user_id == user_id)).one()
    from app.billing.service import user_limits

    limit = user_limits(session, user_id).stickers
    if count >= limit:
        raise _err("STICKER_LIMIT", f"最多收藏 {limit} 个表情，先删掉一些吧；会员可以收藏更多", 409)


def _first_position(session: Session, user_id: uuid.UUID) -> int:
    """New stickers go first."""
    low = session.exec(select(func.min(UserSticker.position)).where(UserSticker.user_id == user_id)).one()
    return (low if low is not None else 1) - 1


def _store(session: Session, user_id: uuid.UUID, encoded: Path) -> MediaObject:
    data = encoded.read_bytes()
    from app.compliance import (
        moderation,  # 内容审核 (off unless CONTENT_MODERATION is set)
    )

    moderation.check_image_bytes(session, data, kind="sticker", user_id=user_id)
    media = MediaObject(
        owner_id=user_id, purpose="STICKER", filename="sticker.webp", mime_type="image/webp",
        size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
        upload_token_hash=hashlib.sha256(secrets.token_bytes(16)).hexdigest(),
        expires_at=utc_now(), status="READY", uploaded_at=utc_now(),
    )
    target = media_path(media.id)
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(encoded, target)
    session.add(media)
    return media


def _save(session: Session, user_id: uuid.UUID, media_id: uuid.UUID) -> UserSticker:
    item = UserSticker(user_id=user_id, media_id=media_id, position=_first_position(session, user_id))
    session.add(item)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise _err("STICKER_EXISTS", "已经收藏过了", 409)
    session.refresh(item)
    return item


@router.get("/me", response_model=list[StickerPublic])
def list_my_stickers(session: SessionDep, current_user: CurrentUser, response: Response) -> list[StickerPublic]:
    """Newest first. X-Sticker-Limit carries the plan's cap (billing/plans.py) so the panel can show n/limit."""
    from app.billing.service import user_limits

    response.headers["X-Sticker-Limit"] = str(user_limits(session, current_user.id).stickers)
    rows = session.exec(
        select(UserSticker, MediaObject).join(MediaObject, col(MediaObject.id) == col(UserSticker.media_id))
        .where(UserSticker.user_id == current_user.id, MediaObject.status == "READY")
        .order_by(col(UserSticker.position), col(UserSticker.created_at).desc())
    ).all()
    return [StickerPublic(id=item.id, media_id=item.media_id, position=item.position, mime_type=media.mime_type,
                          size_bytes=media.size_bytes, mine=media.owner_id == current_user.id,
                          created_at=item.created_at) for item, media in rows]


@router.post("/me", response_model=StickerPublic, status_code=status.HTTP_201_CREATED)
async def favorite_sticker(session: SessionDep, current_user: CurrentUser, data: StickerFavorite) -> StickerPublic:
    """Save a sticker or picture you can see (in a message, post or comment). A sticker is shared as is; a
    picture is copied into a new sticker of yours (240 px WebP)."""

    def prepare() -> MediaObject:
        media = session.get(MediaObject, data.media_id)
        if media is None or media.status != "READY":
            raise _err("MEDIA_NOT_FOUND", "Media not found", 404)
        require_media_access(session, current_user, media)
        if media.purpose != "STICKER" and media.mime_type not in IMAGE_FORMATS:
            raise _err("STICKER_NOT_IMAGE", "只能收藏图片或表情", 415)
        if session.exec(select(UserSticker.id).where(
            UserSticker.user_id == current_user.id, UserSticker.media_id == media.id
        )).first() is not None:
            raise _err("STICKER_EXISTS", "已经收藏过了", 409)
        _check_room(session, current_user.id)
        session.expunge(media)
        session.rollback()
        return media

    media = await run_in_threadpool(prepare)
    if media.purpose == "STICKER":
        item = await run_in_threadpool(_save, session, current_user.id, media.id)
        return await run_in_threadpool(_public, session, item, current_user.id)
    root = Path(settings.MEDIA_ROOT)
    try:
        encoded = await run_in_threadpool(image_to_sticker, media_path(media.id), media.mime_type, root)
    except StickerError as exc:
        raise _err(exc.code, exc.message, exc.status_code)

    def finish() -> StickerPublic:
        try:
            copy = _store(session, current_user.id, encoded)
        except BaseException:
            encoded.unlink(missing_ok=True)
            raise
        item = _save(session, current_user.id, copy.id)
        return _public(session, item, current_user.id)

    return await run_in_threadpool(finish)


@router.post("/me/upload", response_model=StickerUploadResult, status_code=status.HTTP_201_CREATED)
async def upload_sticker(session: SessionDep, current_user: CurrentUser, request: Request) -> StickerUploadResult:
    """The file is the request body; Content-Type says what it is: image/gif, image/webp, image/png,
    image/jpeg (<= 2 MB) or video/mp4, video/quicktime, video/webm (<= 10 MB; the first
    STICKER_VIDEO_MAX_SECONDS seconds become an animated sticker, no sound)."""
    mime = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if mime not in IMAGE_TYPES and mime not in VIDEO_TYPES:
        raise _err("STICKER_TYPE", "只支持 GIF、WebP、PNG、JPEG 图片和 MP4、MOV、WebM 视频", 415)
    limit = MAX_IMAGE_UPLOAD if mime in IMAGE_TYPES else MAX_VIDEO_UPLOAD
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise _err("STICKER_TOO_LARGE", f"文件不能超过 {limit // (1024 * 1024)} MB", 413)

    def room() -> None:
        _check_room(session, current_user.id)
        session.rollback()

    await run_in_threadpool(room)
    root = Path(settings.MEDIA_ROOT)
    root.mkdir(parents=True, exist_ok=True)
    raw_path: Path | None = None
    encoded: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=root, prefix=".sticker-raw-", delete=False) as raw:
            raw_path = Path(raw.name)
            total = 0
            async for chunk in request.stream():
                total += len(chunk)
                if total > limit:
                    raise _err("STICKER_TOO_LARGE", f"文件不能超过 {limit // (1024 * 1024)} MB", 413)
                raw.write(chunk)
        if total == 0:
            raise _err("STICKER_EMPTY", "文件是空的", 422)
        if settings.MEDIA_CLAMD_HOST or settings.MEDIA_CLAMD_SOCKET:
            try:
                await run_in_threadpool(scan_with_clamd, raw_path, settings.MEDIA_CLAMD_HOST,
                                        settings.MEDIA_CLAMD_PORT, settings.MEDIA_CLAMD_SOCKET)
            except MalwareDetected:
                raise _err("MEDIA_MALWARE_DETECTED", "文件不安全", 415)
            except ScannerUnavailable:
                raise _err("MEDIA_SCANNER_UNAVAILABLE", "暂时无法检查文件，请稍后再试", 503)
        notice = None
        try:
            if mime in IMAGE_TYPES:
                encoded = await run_in_threadpool(image_to_sticker, raw_path, mime, root)
            else:
                encoded, trimmed = await run_in_threadpool(video_to_sticker, raw_path, mime, root)
                if trimmed:
                    seconds = settings.STICKER_VIDEO_MAX_SECONDS
                    notice = f"视频超过 {seconds} 秒，已截取前 {seconds} 秒做成表情"
        except StickerError as exc:
            raise _err(exc.code, exc.message, exc.status_code)

        def finish() -> StickerPublic:
            nonlocal encoded
            _check_room(session, current_user.id)
            assert encoded is not None
            media = _store(session, current_user.id, encoded)
            encoded = None
            try:
                item = _save(session, current_user.id, media.id)
            except BaseException:
                remove_media_files(media.id)
                raise
            return _public(session, item, current_user.id)

        sticker = await run_in_threadpool(finish)
        return StickerUploadResult(sticker=sticker, notice=notice)
    finally:
        if raw_path is not None:
            raw_path.unlink(missing_ok=True)
        if encoded is not None:
            encoded.unlink(missing_ok=True)


@router.delete("/me/{sticker_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sticker(session: SessionDep, current_user: CurrentUser, sticker_id: uuid.UUID) -> Response:
    """Remove from your stickers. Your own upload's picture is deleted too once no one else saved it and it was
    never sent; otherwise it stays for those messages and people."""
    item = session.get(UserSticker, sticker_id)
    if item is None or item.user_id != current_user.id:
        raise _err("STICKER_NOT_FOUND", "Sticker not found", 404)
    media_id = item.media_id
    session.delete(item)
    session.flush()
    media = session.get(MediaObject, media_id)
    drop = (
        media is not None and media.owner_id == current_user.id and media.status != "DELETED"
        and session.exec(select(UserSticker.id).where(UserSticker.media_id == media_id)).first() is None
        and session.exec(select(MessageSticker.id).where(MessageSticker.media_id == media_id)).first() is None
        and not has_content_refs(session, media_id)
    )
    if drop and media is not None:
        media.status = "DELETED"
        session.add(media)
    session.commit()
    if drop:
        remove_media_files(media_id)
    return Response(status_code=204)


@router.put("/me/order", response_model=list[StickerPublic])
def reorder_stickers(
    session: SessionDep, current_user: CurrentUser, data: StickerOrder, response: Response
) -> list[StickerPublic]:
    """sticker_ids: all of your stickers, in the new order."""
    items = session.exec(select(UserSticker).where(UserSticker.user_id == current_user.id)).all()
    by_id = {item.id: item for item in items}
    if len(set(data.sticker_ids)) != len(data.sticker_ids) or set(data.sticker_ids) != set(by_id):
        raise _err("STICKER_ORDER_MISMATCH", "List every one of your stickers exactly once", 409)
    for position, sticker_id in enumerate(data.sticker_ids):
        by_id[sticker_id].position = position
        session.add(by_id[sticker_id])
    session.commit()
    return list_my_stickers(session, current_user, response)

