import logging
import secrets
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import func
from sqlmodel import select

from app import crud
from app.access_log import log_access
from app.api.deps import (
    CurrentUser,
    SessionDep,
    get_current_active_superuser,
    issue_access_token,
)
from app.core import security
from app.core.config import settings
from app.core.google_id import GoogleTokenError, verify_google_credential
from app.core.ratelimit import client_ip, ensure_below, rate_limit, record
from app.email_codes import (
    CODE_TTL,
    RESEND_SECONDS,
    check_code,
    issue_code,
    mail_code,
    mail_reset_code,
    recent_unconsumed_count,
)
from app.models import (
    EmailCodeRequest,
    EmailCodeSent,
    GoogleLogin,
    GoogleLoginResult,
    Message,
    NewPassword,
    NewPasswordWithCode,
    Token,
    User,
    UserIdentity,
    UserPublic,
    get_datetime_utc,
)
from app.utils import (
    generate_password_reset_token,
    generate_reset_password_email,
    send_email,
    verify_password_reset_token,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["login"])

RECOVERY_MESSAGE = "If that email is registered, we sent a password recovery link"


@router.post("/login/access-token")
def login_access_token(
    request: Request,
    session: SessionDep,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
) -> Token:
    """
    OAuth2 compatible token login, get an access token for future requests
    """
    # Only failed attempts count, so a class signing in together on campus
    # Wi-Fi is not throttled; the check runs before any password hashing.
    email_key = form_data.username.strip().lower()
    ip = client_ip(request)
    ensure_below("login:email", email_key, settings.RATE_LIMIT_LOGIN_PER_EMAIL)
    ensure_below("login:ip", ip, settings.RATE_LIMIT_LOGIN_PER_IP)
    user = crud.authenticate(
        session=session, email=form_data.username, password=form_data.password
    )
    if not user or not user.is_active:
        record("login:email", email_key, settings.RATE_LIMIT_LOGIN_PER_EMAIL)
        record("login:ip", ip, settings.RATE_LIMIT_LOGIN_PER_IP)
        known = user or crud.get_user_by_email(
            session=session, email=form_data.username
        )
        log_access(session, request, "LOGIN_FAILED", known.id if known else None)
        if not user:
            raise HTTPException(status_code=400, detail="Incorrect email or password")
        raise HTTPException(status_code=400, detail="Inactive user")
    log_access(session, request, "LOGIN", user.id)
    return Token(access_token=issue_access_token(user))


def _google_error(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={"code": code, "message": message})


@router.post("/login/google", response_model=GoogleLoginResult)
def login_google(
    request: Request, session: SessionDep, body: GoogleLogin
) -> GoogleLoginResult:
    """Sign in (or sign up) with a Google ID token from Google Identity Services.

    The account is found by the Google ``sub`` (user_identity), else by the
    verified email (then linked). With no account, a new one is created only
    when the request carries the sign-up consents (``terms_version`` and
    ``cross_border_consent``); without them the answer is ``needs_consent``
    with the Google name and email, and the page asks for consent and sends
    the same credential again.
    """
    if not settings.GOOGLE_OAUTH_CLIENT_ID:
        raise HTTPException(
            status_code=404,
            detail={"code": "GOOGLE_LOGIN_OFF", "message": "暂未开通 Google 登录"},
        )
    ip = client_ip(request)
    ensure_below("login:ip", ip, settings.RATE_LIMIT_LOGIN_PER_IP)
    try:
        claims = verify_google_credential(body.credential)
    except GoogleTokenError as exc:
        record("login:ip", ip, settings.RATE_LIMIT_LOGIN_PER_IP)
        logger.info("Google sign-in rejected: %s", exc)
        raise _google_error(
            "GOOGLE_TOKEN_INVALID", "Google 登录没有成功，请再试一次"
        ) from exc
    if not claims.email_verified:
        raise _google_error(
            "GOOGLE_EMAIL_UNVERIFIED", "这个 Google 账号的邮箱还没验证，请换个方式登录"
        )
    identity = session.exec(
        select(UserIdentity).where(
            UserIdentity.provider == "google", UserIdentity.subject == claims.subject
        )
    ).first()
    user = session.get(User, identity.user_id) if identity else None
    if user is None:
        user = session.exec(
            select(User).where(func.lower(User.email) == claims.email)
        ).first()
    created = False
    if user is None:
        terms = (body.terms_version or "").strip()
        if not terms or body.cross_border_consent is not True:
            return GoogleLoginResult(
                needs_consent=True, email=claims.email, name=claims.name
            )
        rate_limit("signup:ip", ip, settings.RATE_LIMIT_SIGNUP_PER_IP)
        now = get_datetime_utc()
        user = User(
            email=claims.email,
            full_name=claims.name or claims.email.split("@")[0][:40],
            # No password: 「忘记密码」 can set one later.
            hashed_password=security.get_password_hash(secrets.token_urlsafe(32)),
            terms_version=terms,
            terms_accepted_at=now,
            cross_border_consent_at=now,
        )
        session.add(user)
        session.flush()
        created = True
    if not user.is_active:
        raise _google_error("ACCOUNT_INACTIVE", "这个账号已停用")
    if identity is None:
        identity = UserIdentity(
            user_id=user.id, provider="google", subject=claims.subject
        )
    identity.email = claims.email
    identity.last_login_at = get_datetime_utc()
    session.add(identity)
    session.commit()
    session.refresh(user)
    log_access(session, request, "REGISTER" if created else "LOGIN", user.id)
    return GoogleLoginResult(
        access_token=issue_access_token(user),
        created=created,
        email=user.email,
        name=user.full_name,
    )


@router.post("/login/test-token", response_model=UserPublic)
def test_token(current_user: CurrentUser) -> Any:
    """
    Test access token
    """
    return current_user


@router.post("/password-recovery/{email}")
def recover_password(email: str, request: Request, session: SessionDep) -> Message:
    """
    Password Recovery

    The answer is the same whether or not the email is registered and whether
    or not the email could be sent; failures are only logged. The frontend
    hides 「忘记密码」 when /utils/public-config says emails are disabled.
    """
    rate_limit("recovery:ip", client_ip(request), settings.RATE_LIMIT_RECOVERY_PER_IP)
    rate_limit(
        "recovery:email", email.strip().lower(), settings.RATE_LIMIT_RECOVERY_PER_EMAIL
    )
    user = crud.get_user_by_email(session=session, email=email)
    if user is not None and user.is_active:
        if not settings.emails_enabled:
            logger.warning(
                "Password recovery requested but email is not configured",
                extra={"user_id": str(user.id)},
            )
        else:
            try:
                password_reset_token = generate_password_reset_token(
                    email=user.email, version=user.token_version
                )
                email_data = generate_reset_password_email(
                    email_to=user.email, email=user.email, token=password_reset_token
                )
                send_email(
                    email_to=user.email,
                    subject=email_data.subject,
                    html_content=email_data.html_content,
                )
            except Exception:
                logger.exception(
                    "Password recovery email failed", extra={"user_id": str(user.id)}
                )
    return Message(message=RECOVERY_MESSAGE)


@router.post("/email-code", response_model=EmailCodeSent)
def request_email_code(
    request: Request,
    session: SessionDep,
    body: EmailCodeRequest,
    background: BackgroundTasks,
) -> EmailCodeSent:
    """
    Email a 6-digit verification code (``purpose`` signup or reset).

    Valid 10 minutes, 5 tries; a new code for the same address after 60 s
    (429 EMAIL_CODE_COOLDOWN), plus hourly caps per address and per IP.
    For ``reset`` the answer is the same whether or not the address is
    registered. 400 EMAILS_DISABLED when the server cannot send email (or,
    for signup, when sign-up does not ask for a code).
    """
    if body.purpose == "signup" and not settings.email_code_required:
        raise HTTPException(
            status_code=400,
            detail={"code": "EMAILS_DISABLED", "message": "注册暂时不需要邮箱验证码"},
        )
    if not settings.emails_enabled:
        raise HTTPException(
            status_code=400,
            detail={"code": "EMAILS_DISABLED", "message": "邮件服务还没有开通"},
        )
    email = str(body.email)
    rate_limit(
        "email-code:ip", client_ip(request), settings.RATE_LIMIT_EMAIL_CODE_PER_IP
    )
    rate_limit(
        "email-code:email",
        email.strip().lower(),
        settings.RATE_LIMIT_EMAIL_CODE_PER_EMAIL,
    )
    user = crud.get_user_by_email(session=session, email=email)
    if body.purpose == "signup" and user is not None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "EMAIL_TAKEN",
                "message": "这个邮箱已经注册过了，可以直接登录",
            },
        )
    row, code = issue_code(session, email, body.purpose)
    recent = recent_unconsumed_count(session, email, body.purpose)
    prefer_fallback = recent >= 2 and recent % 2 == 0
    if body.purpose == "signup":
        if not mail_code(email, code, "signup", prefer_fallback=prefer_fallback):
            session.delete(row)
            session.commit()
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "EMAIL_SEND_FAILED",
                    "message": "验证码发送失败，请稍后再试",
                },
            )
    elif user is not None and user.is_active:
        # Sent after the answer, so the reply looks and times the same for
        # unregistered addresses (whose code row is stored but never sent).
        background.add_task(
            mail_reset_code,
            row.id,
            user.email,
            code,
            prefer_fallback=prefer_fallback,
        )
    return EmailCodeSent(
        message="验证码已发送，请查收邮件",
        resend_after=RESEND_SECONDS,
        expires_in=int(CODE_TTL.total_seconds()),
    )


@router.post("/password-reset/code")
def reset_password_with_code(
    request: Request, session: SessionDep, body: NewPasswordWithCode
) -> Message:
    """
    Reset the password with an emailed code (``/email-code`` purpose reset).
    """
    rate_limit(
        "reset:ip", client_ip(request), settings.RATE_LIMIT_RESET_PASSWORD_PER_IP
    )
    email = str(body.email)
    row = check_code(session, email, "reset", body.code)
    user = crud.get_user_by_email(session=session, email=email)
    if user is None or not user.is_active:
        session.rollback()
        raise HTTPException(
            status_code=400,
            detail={"code": "EMAIL_CODE_INVALID", "message": "验证码不对，请重新获取"},
        )
    user.hashed_password = security.get_password_hash(body.new_password)
    user.token_version += 1
    session.add(user)
    session.add(row)
    log_access(session, request, "PASSWORD_RESET", user.id)
    return Message(message="密码已重置，请用新密码登录")


@router.post("/reset-password/")
def reset_password(request: Request, session: SessionDep, body: NewPassword) -> Message:
    """
    Reset password
    """
    rate_limit(
        "reset:ip", client_ip(request), settings.RATE_LIMIT_RESET_PASSWORD_PER_IP
    )
    claims = verify_password_reset_token(token=body.token)
    if not claims:
        raise HTTPException(status_code=400, detail="Invalid token")
    email, version = claims
    user = crud.get_user_by_email(session=session, email=email)
    if not user or user.token_version != version:
        # Unknown user, a link that was already used, or one issued before a
        # later password or email change: all look like a bad link.
        raise HTTPException(status_code=400, detail="Invalid token")
    elif not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    user.hashed_password = security.get_password_hash(body.new_password)
    user.token_version += 1
    session.add(user)
    log_access(session, request, "PASSWORD_RESET", user.id)
    return Message(message="Password updated successfully")


@router.post(
    "/password-recovery-html-content/{email}",
    dependencies=[Depends(get_current_active_superuser)],
    response_class=HTMLResponse,
)
def recover_password_html_content(email: str, session: SessionDep) -> Any:
    """
    HTML Content for Password Recovery
    """
    user = crud.get_user_by_email(session=session, email=email)

    if not user:
        raise HTTPException(
            status_code=404,
            detail="The user with this username does not exist in the system.",
        )
    password_reset_token = generate_password_reset_token(
        email=email, version=user.token_version
    )
    email_data = generate_reset_password_email(
        email_to=user.email, email=email, token=password_reset_token
    )

    return HTMLResponse(
        content=email_data.html_content, headers={"subject:": email_data.subject}
    )
