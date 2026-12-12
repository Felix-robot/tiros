"""内容审核: Tencent Cloud 文本内容安全 (TMS TextModeration) and 图片内容安全
(IMS ImageModeration), switched by CONTENT_MODERATION (tencent | fake | off).

Policy: Block → 400 CONTENT_BLOCKED 「内容可能违反社区规范，请修改后再发」;
Review → allowed, a ModerationFlag row waits in the admin queue; timeout or
error → allowed and logged (fail-open), counted in ``stats``.
Tiro's own outputs are not sent (the LLM already filters them).
"""

from __future__ import annotations

import base64
import logging
import threading
import uuid
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlmodel import Session

from app.compliance.models import ModerationFlag
from app.core import tencent_api
from app.core.config import settings

logger = logging.getLogger(__name__)

BLOCKED_MESSAGE = "内容可能违反社区规范，请修改后再发"
# TMS takes at most 10,000 characters per call; IMS FileContent at most ~5 MB.
TEXT_LIMIT = 10_000
IMAGE_LIMIT = 4 * 1024 * 1024

stats: Counter[str] = Counter()
_stats_lock = threading.Lock()


def _count(key: str) -> None:
    with _stats_lock:
        stats[key] += 1


# Billed Tencent calls, kept in Redis (persistent) so ops/quota_watch.py can
# compare them with the free package: quota:{tms|ims}:total and
# quota:{tms|ims}:day:YYYY-MM-DD (Asia/Shanghai, kept 90 days).
USAGE_TZ = ZoneInfo("Asia/Shanghai")


def usage_keys(service: str, now: datetime | None = None) -> tuple[str, str]:
    day = (now or datetime.now(USAGE_TZ)).astimezone(USAGE_TZ).date().isoformat()
    return f"quota:{service}:total", f"quota:{service}:day:{day}"


def _count_call(service: str) -> None:
    from app.core import ratelimit

    redis = ratelimit._redis()
    if redis is None:
        return
    total, day = usage_keys(service)
    try:
        pipe = redis.pipeline()
        pipe.incr(total)
        pipe.incr(day)
        pipe.expire(day, 90 * 86400)
        pipe.execute()
    except Exception as exc:  # never break moderation for a counter
        logger.warning("moderation usage counter failed: %s", exc)


@dataclass(frozen=True)
class Verdict:
    suggestion: str  # Pass / Review / Block
    label: str = ""


class ContentBlocked(HTTPException):
    def __init__(self) -> None:
        super().__init__(
            status_code=400,
            detail={"code": "CONTENT_BLOCKED", "message": BLOCKED_MESSAGE},
        )


def enabled() -> bool:
    return settings.CONTENT_MODERATION != "off"


# ---------------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------------

# Words the fake moderator blocks / sends to review (local tests and e2e only).
FAKE_BLOCK = ("违规测试词", "fake-block")
FAKE_REVIEW = ("待复核测试词", "fake-review")


def _fake_text(text: str) -> Verdict:
    if any(w in text for w in FAKE_BLOCK):
        return Verdict("Block", "Illegal")
    if any(w in text for w in FAKE_REVIEW):
        return Verdict("Review", "Ad")
    return Verdict("Pass")


def _tencent_text(text: str, user_id: uuid.UUID | None) -> Verdict:
    body: dict[str, object] = {
        "Content": base64.b64encode(text[:TEXT_LIMIT].encode()).decode(),
    }
    if settings.TENCENT_TMS_BIZTYPE:
        body["BizType"] = settings.TENCENT_TMS_BIZTYPE
    if user_id is not None:
        body["User"] = {"UserId": user_id.hex}
    _count_call("tms")
    r = tencent_api.call(
        service="tms",
        action="TextModeration",
        version="2020-12-29",
        region=settings.TENCENT_MODERATION_REGION,
        body=body,
        timeout=settings.MODERATION_TIMEOUT_SECONDS,
    )
    return Verdict(str(r.get("Suggestion") or "Pass"), str(r.get("Label") or ""))


def _shrink(data: bytes) -> bytes:
    """First frame, at most 1024 px, JPEG: small enough for IMS and fast to send."""

    import io

    from PIL import Image

    with Image.open(io.BytesIO(data)) as im:
        im.seek(0)
        frame = im.convert("RGB")
        frame.thumbnail((1024, 1024))
        out = io.BytesIO()
        frame.save(out, "JPEG", quality=80)
        return out.getvalue()


def _tencent_image(data: bytes, user_id: uuid.UUID | None) -> Verdict:
    try:
        data = _shrink(data)
    except Exception:  # not decodable here: send as is
        pass
    body: dict[str, object] = {"FileContent": base64.b64encode(data).decode()}
    if settings.TENCENT_IMS_BIZTYPE:
        body["BizType"] = settings.TENCENT_IMS_BIZTYPE
    if user_id is not None:
        body["User"] = {"UserId": user_id.hex}
    _count_call("ims")
    r = tencent_api.call(
        service="ims",
        action="ImageModeration",
        version="2020-12-29",
        region=settings.TENCENT_MODERATION_REGION,
        body=body,
        timeout=settings.MODERATION_TIMEOUT_SECONDS + 2,
    )
    return Verdict(str(r.get("Suggestion") or "Pass"), str(r.get("Label") or ""))


def _fake_image(data: bytes) -> Verdict:
    return _fake_text(data[:4096].decode("latin-1"))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _flag(
    session: Session | None,
    *,
    kind: str,
    user_id: uuid.UUID | None,
    excerpt: str,
    label: str,
    ref_id: object = None,
    media_id: uuid.UUID | None = None,
) -> None:
    if session is None:
        return
    flag = ModerationFlag(
        kind=kind,
        user_id=user_id,
        ref_id=str(ref_id) if ref_id is not None else None,
        excerpt=excerpt[:500],
        media_id=media_id,
        label=label[:64],
    )
    # A session of its own: the caller's transaction is left untouched.
    try:
        with Session(session.get_bind()) as own:
            own.add(flag)
            own.commit()
    except Exception:  # pragma: no cover
        logger.exception("moderation flag not saved")


def check_text(
    session: Session | None,
    text: str | None,
    *,
    kind: str,
    user_id: uuid.UUID | None = None,
    ref_id: object = None,
) -> Verdict:
    """Raise ContentBlocked for Block; flag Review; allow on errors."""

    text = (text or "").strip()
    if not text or not enabled():
        return Verdict("Pass")
    try:
        if settings.CONTENT_MODERATION == "fake":
            verdict = _fake_text(text)
        else:
            verdict = _tencent_text(text, user_id)
    except Exception as exc:  # fail-open
        _count("error")
        logger.warning("text moderation failed (%s): %s", kind, exc)
        return Verdict("Pass", "error")
    _count(verdict.suggestion.lower())
    if verdict.suggestion == "Block":
        logger.info("moderation blocked %s from %s (%s)", kind, user_id, verdict.label)
        raise ContentBlocked()
    if verdict.suggestion == "Review":
        _flag(session, kind=kind, user_id=user_id, excerpt=text,
              label=verdict.label, ref_id=ref_id)
    return verdict


def check_texts(
    session: Session | None,
    parts: list[str | None],
    *,
    kind: str,
    user_id: uuid.UUID | None = None,
    ref_id: object = None,
) -> Verdict:
    """Several fields in one call (name + headline + bio...)."""

    joined = "\n".join(p.strip() for p in parts if p and p.strip())
    return check_text(session, joined, kind=kind, user_id=user_id, ref_id=ref_id)


def check_image_bytes(
    session: Session | None,
    data: bytes,
    *,
    kind: str = "image",
    user_id: uuid.UUID | None = None,
    media_id: uuid.UUID | None = None,
) -> Verdict:
    if not data or not enabled():
        return Verdict("Pass")
    try:
        if settings.CONTENT_MODERATION == "fake":
            verdict = _fake_image(data)
        else:
            verdict = _tencent_image(data, user_id)
    except Exception as exc:  # fail-open
        _count("error")
        logger.warning("image moderation failed (%s): %s", media_id, exc)
        return Verdict("Pass", "error")
    _count(verdict.suggestion.lower())
    if verdict.suggestion == "Block":
        logger.info("moderation blocked image %s from %s (%s)", media_id, user_id, verdict.label)
        raise ContentBlocked()
    if verdict.suggestion == "Review":
        _flag(session, kind=kind, user_id=user_id, excerpt="", label=verdict.label,
              media_id=media_id, ref_id=media_id)
    return verdict


def check_image_file(
    session: Session | None,
    path: Path,
    *,
    kind: str = "image",
    user_id: uuid.UUID | None = None,
    media_id: uuid.UUID | None = None,
) -> Verdict:
    if not enabled():
        return Verdict("Pass")
    try:
        data = path.read_bytes()
    except OSError as exc:
        _count("error")
        logger.warning("image moderation could not read %s: %s", path, exc)
        return Verdict("Pass", "error")
    return check_image_bytes(session, data, kind=kind, user_id=user_id, media_id=media_id)
