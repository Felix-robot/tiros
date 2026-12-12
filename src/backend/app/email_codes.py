"""Emailed 6-digit verification codes for sign-up and password reset.

* Only an HMAC of the code (keyed with SECRET_KEY) is stored.
* A code is valid for ``CODE_TTL`` and allows ``MAX_ATTEMPTS`` wrong tries;
  asking for a new one replaces the old one (only the newest counts).
* The same address can ask again after ``RESEND_SECONDS``; the hourly caps
  per address and per IP are rate limits (RATE_LIMIT_EMAIL_CODE_*).
* The mail is plain: the code, how long it lasts, and "ignore if not you".
"""

import hashlib
import hmac
import logging
import math
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import HTTPException
from sqlmodel import Session, col, select

from app.core import tencent_ses
from app.core.config import settings
from app.core.db import engine
from app.models import EmailCode
from app.utils import render_email_template, send_email

logger = logging.getLogger(__name__)

Purpose = Literal["signup", "reset"]

# 30 min: Gmail→QQ mail sometimes arrives late or in the junk folder (12-12 a tester's
# code expired before they found it).
CODE_TTL = timedelta(minutes=30)
MAX_ATTEMPTS = 5
RESEND_SECONDS = 60

ACTIONS: dict[str, str] = {"signup": "注册 Tiros", "reset": "重置 Tiros 密码"}


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def hash_code(email: str, purpose: str, code: str) -> str:
    message = f"{purpose}:{normalize_email(email)}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def _error(status: int, code: str, message: str, **headers: str) -> HTTPException:
    return HTTPException(
        status_code=status,
        detail={"code": code, "message": message},
        headers=headers or None,
    )


def _latest(session: Session, email: str, purpose: str) -> EmailCode | None:
    return session.exec(
        select(EmailCode)
        .where(EmailCode.email == normalize_email(email))
        .where(EmailCode.purpose == purpose)
        .order_by(col(EmailCode.created_at).desc())
    ).first()


def issue_code(session: Session, email: str, purpose: Purpose) -> tuple[EmailCode, str]:
    """Store a fresh code for ``email``; returns the row and the code (the
    caller mails it, and deletes the row if the mail fails).

    Raises 429 EMAIL_CODE_COOLDOWN while the previous code is under
    RESEND_SECONDS old."""

    now = _now()
    last = _latest(session, email, purpose)
    if last is not None:
        wait = RESEND_SECONDS - (now - _aware(last.created_at)).total_seconds()
        if wait > 0:
            seconds = max(1, math.ceil(wait))
            raise _error(
                429,
                "EMAIL_CODE_COOLDOWN",
                f"验证码刚发过，请 {seconds} 秒后再试",
                **{"Retry-After": str(seconds)},
            )
    code = f"{secrets.randbelow(1_000_000):06d}"
    row = EmailCode(
        email=normalize_email(email),
        purpose=purpose,
        code_hash=hash_code(email, purpose, code),
        created_at=now,
        expires_at=now + CODE_TTL,
    )
    session.add(row)
    session.commit()
    return row, code


def check_code(session: Session, email: str, purpose: Purpose, code: str) -> EmailCode:
    """The matching code row, not yet committed as used: the caller sets
    ``consumed_at`` in the same commit as the change it protects.

    A wrong code counts one attempt (committed right away); errors are 400
    with codes EMAIL_CODE_INVALID / EMAIL_CODE_EXPIRED / EMAIL_CODE_LOCKED."""

    row = _latest(session, email, purpose)
    if row is None or row.consumed_at is not None:
        raise _error(400, "EMAIL_CODE_INVALID", "验证码不对，请重新获取")
    if _aware(row.expires_at) <= _now():
        raise _error(400, "EMAIL_CODE_EXPIRED", "验证码已过期，请重新获取")
    if row.attempts >= MAX_ATTEMPTS:
        raise _error(400, "EMAIL_CODE_LOCKED", "验证码错误次数太多，请重新获取")
    given = code.strip()
    want = hash_code(email, purpose, given)
    if not hmac.compare_digest(row.code_hash, want):
        # A resend must not void the earlier mail: it may simply have arrived late.
        # Accept any recent, unexpired, unused code of the same address.
        now = _now()
        for older in session.exec(
            select(EmailCode)
            .where(EmailCode.email == normalize_email(email))
            .where(EmailCode.purpose == purpose)
            .where(col(EmailCode.consumed_at).is_(None))
            .order_by(col(EmailCode.created_at).desc())
            .limit(5)
        ).all():
            if (
                older.id != row.id
                and _aware(older.expires_at) > now
                and hmac.compare_digest(older.code_hash, want)
            ):
                older.consumed_at = now
                row.consumed_at = now
                session.add(older)
                session.add(row)
                return older
    if not hmac.compare_digest(row.code_hash, want):
        row.attempts += 1
        session.add(row)
        session.commit()
        left = MAX_ATTEMPTS - row.attempts
        if left <= 0:
            raise _error(400, "EMAIL_CODE_LOCKED", "验证码错误次数太多，请重新获取")
        raise _error(400, "EMAIL_CODE_INVALID", f"验证码不对，还可以再试 {left} 次")
    row.consumed_at = _now()
    session.add(row)
    return row


def code_email(code: str, purpose: Purpose) -> tuple[str, str, str]:
    """(subject, html, text) of the code mail."""

    action = ACTIONS[purpose]
    subject = f"Tiros 验证码 {code}"
    html = render_email_template(
        template_name="email_code.html",
        context={"subject": subject, "action": action, "code": code},
    )
    text = (
        f"Tiros\n\n{action}的验证码是：{code}\n\n30 分钟内有效，如非本人操作请忽略。\n"
    )
    return subject, html, text


def recent_unconsumed_count(session: Session, email: str, purpose: Purpose) -> int:
    """Count unexpired, unconsumed codes sent to this address within CODE_TTL."""
    now = _now()
    rows = session.exec(
        select(EmailCode)
        .where(EmailCode.email == normalize_email(email))
        .where(EmailCode.purpose == purpose)
        .where(col(EmailCode.consumed_at).is_(None))
        .where(EmailCode.expires_at > now)
    ).all()
    return len(rows)


def _send_via_default_transport(
    email_to: str, subject: str, html: str, text: str, purpose: Purpose
) -> bool:
    try:
        response = send_email(
            email_to=email_to, subject=subject, html_content=html, text_content=text
        )
    except Exception:
        logger.exception("Verification code email failed", extra={"purpose": purpose})
        return False
    if response is None or getattr(response, "status_code", None) != 250:
        logger.error(
            "Verification code email not accepted: %s",
            getattr(response, "error", None) or response,
            extra={"purpose": purpose},
        )
        return False
    return True


def _send_via_tencent_ses(
    email_to: str, subject: str, code: str, purpose: Purpose
) -> bool:
    if not tencent_ses.enabled():
        return False
    try:
        tencent_ses.send_code(
            email_to, subject, {"code": code, "action": ACTIONS[purpose]}
        )
        logger.info("send email result: tencent ses accepted")
        return True
    except Exception:
        logger.exception(
            "Tencent SES failed, falling back", extra={"purpose": purpose}
        )
        return False


def mail_code(
    email_to: str, code: str, purpose: Purpose, *, prefer_fallback: bool = False
) -> bool:
    """Send the code; False (logged) when no transport accepted it.

    On first send, prefers Tencent Cloud SES (fast for mainland mailboxes) with
    fallback to the configured default transport (Gmail API / SMTP). On resend
    (``prefer_fallback=True``), switches to the default transport first so an
    address whose spam filter quarantined the primary sending domain receives
    the code from an alternate domain/IP.
    """

    subject, html, text = code_email(code, purpose)
    if prefer_fallback and settings.emails_enabled:
        if _send_via_default_transport(email_to, subject, html, text, purpose):
            logger.info("send email result: fallback transport accepted (resend)")
            return True
        if _send_via_tencent_ses(email_to, subject, code, purpose):
            return True
        return False
    if _send_via_tencent_ses(email_to, subject, code, purpose):
        return True
    return _send_via_default_transport(email_to, subject, html, text, purpose)


def mail_reset_code(
    row_id: uuid.UUID, email_to: str, code: str, *, prefer_fallback: bool = False
) -> None:
    """Background send for password reset (the reply never waits on it, so
    it reads the same for unregistered addresses). A failed send deletes
    the code, so the resend wait does not hold the user back."""

    if mail_code(email_to, code, "reset", prefer_fallback=prefer_fallback):
        return
    with Session(engine) as session:
        row = session.get(EmailCode, row_id)
        if row is not None:
            session.delete(row)
            session.commit()
