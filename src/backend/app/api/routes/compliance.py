"""Mainland compliance endpoints: privacy consent, phone binding, the admin
content-review queue (auto-moderation flags + user reports in one list)."""

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlmodel import Field, SQLModel, col, select

from app.agent.models import utc_now
from app.api.deps import CurrentUser, SessionDep, get_current_active_superuser
from app.compliance import moderation, phone
from app.compliance.models import ConsentRecord, ModerationFlag
from app.content.models import Comment, Post
from app.content.models import ContentReport as PostReport
from app.core.config import settings
from app.core.ratelimit import client_ip, rate_limit
from app.messaging.models import CommunityMessage
from app.messaging.models import ContentReport as MessageReport

router = APIRouter(prefix="/compliance", tags=["compliance"])


def _phone_error(exc: phone.PhoneError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}
    )


# --------------------------------------------------------------------------
# Status for the signed-in user
# --------------------------------------------------------------------------


class ComplianceMe(SQLModel):
    terms_version: str | None
    terms_current: str
    needs_consent: bool
    sms_enabled: bool
    phone_masked: str | None
    phone_required_for_posting: bool


@router.get("/me", response_model=ComplianceMe)
def compliance_me(session: SessionDep, current_user: CurrentUser) -> ComplianceMe:
    accepted = current_user.terms_version or ""
    return ComplianceMe(
        terms_version=current_user.terms_version,
        terms_current=settings.TERMS_VERSION,
        needs_consent=accepted < settings.TERMS_VERSION,
        sms_enabled=phone.enabled(),
        phone_masked=phone.mask(phone.phone_of(session, current_user.id)),
        phone_required_for_posting=settings.PHONE_REQUIRED_FOR_POSTING,
    )


# --------------------------------------------------------------------------
# Consent (first-open sheet)
# --------------------------------------------------------------------------


class ConsentIn(SQLModel):
    version: str = Field(min_length=1, max_length=32)
    cross_border: bool = True
    device_id: str | None = Field(default=None, max_length=64)


@router.post("/consent", response_model=ComplianceMe)
def accept_consent(
    session: SessionDep, current_user: CurrentUser, body: ConsentIn
) -> ComplianceMe:
    version = body.version.strip()
    if version > settings.TERMS_VERSION or not body.cross_border:
        raise HTTPException(
            status_code=400, detail={"code": "CONSENT_INVALID", "message": "请重新打开页面后再同意"}
        )
    now = utc_now()
    current_user.terms_version = version
    current_user.terms_accepted_at = now
    current_user.cross_border_consent_at = now
    session.add(current_user)
    session.add(
        ConsentRecord(user_id=current_user.id, device_id=body.device_id, version=version,
                      cross_border=True, created_at=now)
    )
    session.commit()
    session.refresh(current_user)
    return compliance_me(session, current_user)


@router.post("/consent/anonymous", status_code=204)
def accept_consent_anonymous(request: Request, session: SessionDep, body: ConsentIn) -> None:
    """A signed-out visitor agreed on the welcome page (recorded by device id)."""

    rate_limit("consent:ip", client_ip(request), "30/3600")
    if not body.device_id or body.version > settings.TERMS_VERSION:
        raise HTTPException(
            status_code=400, detail={"code": "CONSENT_INVALID", "message": "请重新打开页面后再同意"}
        )
    session.add(ConsentRecord(device_id=body.device_id, version=body.version.strip(),
                              cross_border=body.cross_border))
    session.commit()


# --------------------------------------------------------------------------
# Phone binding
# --------------------------------------------------------------------------


class PhoneCodeIn(SQLModel):
    phone: str = Field(min_length=5, max_length=24)


class PhoneBindIn(SQLModel):
    phone: str = Field(min_length=5, max_length=24)
    code: str = Field(min_length=4, max_length=8)


class PhoneCodeSent(SQLModel):
    phone_masked: str
    expires_in: int = phone.CODE_MINUTES * 60
    resend_in: int = 60


@router.post("/phone/code", response_model=PhoneCodeSent)
def send_phone_code(
    request: Request, session: SessionDep, current_user: CurrentUser, body: PhoneCodeIn
) -> PhoneCodeSent:
    rate_limit("sms:ip", client_ip(request), f"{settings.SMS_PER_IP_PER_HOUR}/3600")
    rate_limit("sms:user", current_user.id, "10/3600")
    try:
        e164 = phone.send_code(session, current_user.id, body.phone)
    except phone.PhoneError as exc:
        raise _phone_error(exc) from exc
    return PhoneCodeSent(phone_masked=phone.mask(e164) or "")


@router.post("/phone", response_model=ComplianceMe)
def bind_phone(session: SessionDep, current_user: CurrentUser, body: PhoneBindIn) -> ComplianceMe:
    try:
        phone.verify_and_bind(session, current_user.id, body.phone, body.code)
    except phone.PhoneError as exc:
        raise _phone_error(exc) from exc
    return compliance_me(session, current_user)


@router.delete("/phone", response_model=ComplianceMe)
def unbind_phone(session: SessionDep, current_user: CurrentUser) -> ComplianceMe:
    phone.unbind(session, current_user.id)
    return compliance_me(session, current_user)


# --------------------------------------------------------------------------
# Admin review queue: auto-moderation 「复核」 flags + open user reports
# --------------------------------------------------------------------------


class QueueItem(SQLModel):
    id: uuid.UUID
    source: str  # auto (内容安全复核) / report_post / report_comment / report_message
    kind: str
    user_id: uuid.UUID | None = None
    reporter_id: uuid.UUID | None = None
    ref_id: str | None = None
    excerpt: str = ""
    media_id: uuid.UUID | None = None
    label: str = ""
    created_at: datetime


class QueueOut(SQLModel):
    items: list[QueueItem]
    moderation_stats: dict[str, int]


@router.get(
    "/moderation-queue",
    response_model=QueueOut,
    dependencies=[Depends(get_current_active_superuser)],
)
def moderation_queue(
    session: SessionDep, limit: int = Query(default=100, ge=1, le=200)
) -> QueueOut:
    items: list[QueueItem] = []
    for f in session.exec(
        select(ModerationFlag).where(ModerationFlag.status == "OPEN")
        .order_by(col(ModerationFlag.created_at).desc()).limit(limit)
    ).all():
        items.append(QueueItem(id=f.id, source="auto", kind=f.kind, user_id=f.user_id,
                               ref_id=f.ref_id, excerpt=f.excerpt, media_id=f.media_id,
                               label=f.label, created_at=f.created_at))
    for r in session.exec(
        select(PostReport).where(PostReport.status == "OPEN")
        .order_by(col(PostReport.created_at).desc()).limit(limit)
    ).all():
        if r.post_id is not None:
            post = session.get(Post, r.post_id)
            excerpt, author = (post.body[:200], post.author_id) if post else ("", None)
            items.append(QueueItem(id=r.id, source="report_post", kind="post",
                                   user_id=author, reporter_id=r.reporter_id,
                                   ref_id=str(r.post_id), excerpt=excerpt,
                                   label=r.reason_code, created_at=r.created_at))
        else:
            comment = session.get(Comment, r.comment_id) if r.comment_id else None
            excerpt, author = (comment.body[:200], comment.author_id) if comment else ("", None)
            items.append(QueueItem(id=r.id, source="report_comment", kind="comment",
                                   user_id=author, reporter_id=r.reporter_id,
                                   ref_id=str(r.comment_id), excerpt=excerpt,
                                   label=r.reason_code, created_at=r.created_at))
    for r in session.exec(
        select(MessageReport).where(MessageReport.status == "OPEN")
        .order_by(col(MessageReport.created_at).desc()).limit(limit)
    ).all():
        msg = session.get(CommunityMessage, r.message_id)
        items.append(QueueItem(id=r.id, source="report_message", kind="message",
                               user_id=getattr(msg, "sender_id", None),
                               reporter_id=r.reporter_id, ref_id=str(r.message_id),
                               excerpt=(getattr(msg, "body", "") or "")[:200],
                               label=r.reason_code, created_at=r.created_at))
    items.sort(key=lambda i: i.created_at, reverse=True)
    return QueueOut(items=items[:limit], moderation_stats=dict(moderation.stats))


@router.post(
    "/moderation-queue/{flag_id}:resolve",
    response_model=QueueItem,
    dependencies=[Depends(get_current_active_superuser)],
)
def resolve_flag(session: SessionDep, current_user: CurrentUser, flag_id: uuid.UUID) -> QueueItem:
    """Mark an auto-moderation flag as handled (reports keep their own
    resolve endpoints: /content-reports/{id}:resolve and the group tools)."""

    f = session.get(ModerationFlag, flag_id)
    if f is None:
        raise HTTPException(status_code=404, detail={"code": "FLAG_NOT_FOUND", "message": "没有这条记录"})
    f.status = "RESOLVED"
    f.resolved_at = utc_now()
    f.resolved_by = current_user.id
    session.add(f)
    session.commit()
    return QueueItem(id=f.id, source="auto", kind=f.kind, user_id=f.user_id, ref_id=f.ref_id,
                     excerpt=f.excerpt, media_id=f.media_id, label=f.label, created_at=f.created_at)
