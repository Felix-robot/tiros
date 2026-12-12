"""手机号绑定: 6-digit SMS code (5 minutes), Tencent Cloud SMS (ap-guangzhou)
or a fake sender that logs the code (SMS_PROVIDER=fake, dev and tests).

Limits: per number 1 code / 60 s and 5 / hour (counted in phone_code, so they
hold even when the general rate limiter is off), per IP SMS_PER_IP_PER_HOUR,
5 wrong tries per code. Numbers are stored as E.164; only +86 mobiles now.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from datetime import timedelta

from sqlmodel import Session, col, func, select

from app.agent.models import utc_now
from app.compliance.models import PhoneCode, UserPhone
from app.core import tencent_api
from app.core.config import settings

logger = logging.getLogger(__name__)

CODE_MINUTES = 5
MAX_TRIES = 5
# Last code per number, for tests and local e2e (fake provider only).
fake_outbox: dict[str, str] = {}


class PhoneError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def enabled() -> bool:
    if settings.SMS_PROVIDER == "fake":
        return True
    if settings.SMS_PROVIDER == "off":
        return False
    return bool(
        settings.TENCENT_SMS_SDK_APP_ID
        and settings.TENCENT_SMS_SIGN_NAME
        and settings.TENCENT_SMS_TEMPLATE_ID
        and tencent_api.has_credentials()
    )


def normalize(raw: str) -> str:
    """「138 0013 8000」/「+86 13800138000」/「8613800138000」→ +8613800138000."""

    digits = re.sub(r"[\s\-()]", "", raw or "")
    if digits.startswith("+86"):
        digits = digits[3:]
    elif digits.startswith("0086"):
        digits = digits[4:]
    elif digits.startswith("86") and len(digits) == 13:
        digits = digits[2:]
    if not re.fullmatch(r"1[3-9]\d{9}", digits):
        raise PhoneError("PHONE_INVALID", "请输入正确的中国大陆手机号")
    return "+86" + digits


def mask(e164: str | None) -> str | None:
    if not e164:
        return None
    local = e164[3:] if e164.startswith("+86") else e164
    return f"{local[:3]}****{local[-4:]}"


def _hash(phone: str, code: str) -> str:
    return hmac.new(
        settings.SECRET_KEY.encode(), f"{phone}:{code}".encode(), hashlib.sha256
    ).hexdigest()


def _send(phone: str, code: str) -> None:
    if settings.SMS_PROVIDER == "fake":
        fake_outbox[phone] = code
        logger.warning("FAKE SMS to %s: code %s", mask(phone), code)
        return
    r = tencent_api.call(
        service="sms",
        action="SendSms",
        version="2021-01-11",
        region=settings.TENCENT_SMS_REGION,
        body={
            "PhoneNumberSet": [phone],
            "SmsSdkAppId": settings.TENCENT_SMS_SDK_APP_ID,
            "SignName": settings.TENCENT_SMS_SIGN_NAME,
            "TemplateId": settings.TENCENT_SMS_TEMPLATE_ID,
            "TemplateParamSet": [code, str(CODE_MINUTES)],
        },
    )
    status = (r.get("SendStatusSet") or [{}])[0]
    if status.get("Code") != "Ok":
        raise tencent_api.TencentApiError(str(status.get("Code")), str(status.get("Message") or ""))


def phone_of(session: Session, user_id) -> str | None:
    row = session.get(UserPhone, user_id)
    return row.phone_e164 if row else None


def send_code(session: Session, user_id, raw_phone: str) -> str:
    if not enabled():
        raise PhoneError("SMS_DISABLED", "暂未开放手机号绑定", 404)
    phone = normalize(raw_phone)
    taken = session.exec(select(UserPhone).where(UserPhone.phone_e164 == phone)).first()
    if taken is not None and taken.user_id != user_id:
        raise PhoneError("PHONE_TAKEN", "这个手机号已绑定其他账号", 409)
    now = utc_now()
    last = session.exec(
        select(PhoneCode.created_at)
        .where(PhoneCode.phone_e164 == phone)
        .order_by(col(PhoneCode.created_at).desc())
    ).first()
    if last is not None:
        last_at = last if last.tzinfo else last.replace(tzinfo=now.tzinfo)
        if now - last_at < timedelta(seconds=60):
            raise PhoneError("RATE_LIMITED", "验证码发送太频繁，请 1 分钟后再试", 429)
    hour = session.exec(
        select(func.count())
        .select_from(PhoneCode)
        .where(PhoneCode.phone_e164 == phone, PhoneCode.created_at > now - timedelta(hours=1))
    ).one()
    if hour >= 5:
        raise PhoneError("RATE_LIMITED", "这个号码 1 小时内验证码已发 5 次，请稍后再试", 429)
    code = f"{secrets.randbelow(1_000_000):06d}"
    try:
        _send(phone, code)
    except Exception as exc:
        logger.warning("sms send failed: %s", exc)
        raise PhoneError("SMS_SEND_FAILED", "短信发送失败，请稍后再试", 502) from exc
    session.add(
        PhoneCode(
            user_id=user_id,
            phone_e164=phone,
            code_hash=_hash(phone, code),
            expires_at=now + timedelta(minutes=CODE_MINUTES),
        )
    )
    session.commit()
    return phone


def verify_and_bind(session: Session, user_id, raw_phone: str, code: str) -> str:
    if not enabled():
        raise PhoneError("SMS_DISABLED", "暂未开放手机号绑定", 404)
    phone = normalize(raw_phone)
    now = utc_now()
    row = session.exec(
        select(PhoneCode)
        .where(
            PhoneCode.phone_e164 == phone,
            PhoneCode.user_id == user_id,
            col(PhoneCode.used_at).is_(None),
        )
        .order_by(col(PhoneCode.created_at).desc())
    ).first()
    expires = None
    if row is not None:
        expires = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=now.tzinfo)
    if row is None or expires is None or expires < now or row.attempts >= MAX_TRIES:
        raise PhoneError("PHONE_CODE_EXPIRED", "验证码已过期，请重新获取")
    if not hmac.compare_digest(row.code_hash, _hash(phone, (code or "").strip())):
        row.attempts += 1
        session.add(row)
        session.commit()
        raise PhoneError("PHONE_CODE_WRONG", "验证码不对，请检查后再输")
    taken = session.exec(select(UserPhone).where(UserPhone.phone_e164 == phone)).first()
    if taken is not None and taken.user_id != user_id:
        raise PhoneError("PHONE_TAKEN", "这个手机号已绑定其他账号", 409)
    row.used_at = now
    session.add(row)
    mine = session.get(UserPhone, user_id)
    if mine is None:
        mine = UserPhone(user_id=user_id, phone_e164=phone, verified_at=now)
    else:
        mine.phone_e164 = phone
        mine.verified_at = now
    session.add(mine)
    session.commit()
    return phone


def unbind(session: Session, user_id) -> None:
    row = session.get(UserPhone, user_id)
    if row is not None:
        session.delete(row)
        session.commit()


def require_phone_for_posting(session: Session, user_id) -> None:
    """For later 实名: call from posting routes; no-op while the flag is off."""

    if settings.PHONE_REQUIRED_FOR_POSTING and enabled() and phone_of(session, user_id) is None:
        raise PhoneError("PHONE_REQUIRED", "发布内容前请先在「设置 → 账号与安全」绑定手机号", 403)
