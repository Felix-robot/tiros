import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import emails
import jwt
from jinja2 import Template
from jwt.exceptions import InvalidTokenError

from app.core import gmail, security
from app.core.config import settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class EmailData:
    html_content: str
    subject: str


def render_email_template(*, template_name: str, context: dict[str, Any]) -> str:
    template_str = (
        Path(__file__).parent / "email-templates" / template_name
    ).read_text(encoding="utf-8")
    template: Template = Template(template_str)
    html_content = template.render(context)
    return html_content


def send_email(
    *,
    email_to: str,
    subject: str = "",
    html_content: str = "",
    text_content: str | None = None,
) -> Any:
    """Send one message through MAIL_TRANSPORT. SMTP: returns the SMTP
    response (None or a failed status when the server did not take it; the
    library does not raise). Gmail API: returns a 250 status on success and
    raises ``GmailSendError`` on failure."""
    assert settings.emails_enabled, "no provided configuration for email variables"
    from_email = settings.EMAILS_FROM_EMAIL
    message = emails.message.Message(
        subject=subject,
        html=html_content,
        text=text_content,
        mail_from=(settings.EMAILS_FROM_NAME, from_email) if from_email else None,
        mail_to=email_to,
    )
    if settings.MAIL_TRANSPORT == "gmail_api":
        gmail.send_raw(message.as_string().encode())
        logger.info("send email result: gmail api accepted")
        return SimpleNamespace(status_code=250, error=None)
    assert from_email  # For type checker
    smtp_options = {"host": settings.SMTP_HOST, "port": settings.SMTP_PORT}
    if settings.SMTP_TLS:
        smtp_options["tls"] = True
    elif settings.SMTP_SSL:
        smtp_options["ssl"] = True
    if settings.SMTP_USER:
        smtp_options["user"] = settings.SMTP_USER
    if settings.SMTP_PASSWORD:
        smtp_options["password"] = settings.SMTP_PASSWORD
    response = message.send(smtp=smtp_options)
    logger.info(f"send email result: {response}")
    return response


def generate_test_email(email_to: str) -> EmailData:
    project_name = settings.PROJECT_NAME
    subject = f"{project_name} - Test email"
    html_content = render_email_template(
        template_name="test_email.html",
        context={"project_name": settings.PROJECT_NAME, "email": email_to},
    )
    return EmailData(html_content=html_content, subject=subject)


def generate_reset_password_email(email_to: str, email: str, token: str) -> EmailData:
    project_name = settings.PROJECT_NAME
    subject = f"{project_name} - Password recovery for user {email}"
    link = f"{settings.FRONTEND_HOST}/reset-password?token={token}"
    html_content = render_email_template(
        template_name="reset_password.html",
        context={
            "project_name": settings.PROJECT_NAME,
            "username": email,
            "email": email_to,
            "valid_hours": settings.EMAIL_RESET_TOKEN_EXPIRE_HOURS,
            "link": link,
        },
    )
    return EmailData(html_content=html_content, subject=subject)


def generate_new_account_email(
    email_to: str, username: str, password: str
) -> EmailData:
    project_name = settings.PROJECT_NAME
    subject = f"{project_name} - New account for user {username}"
    html_content = render_email_template(
        template_name="new_account.html",
        context={
            "project_name": settings.PROJECT_NAME,
            "username": username,
            "password": password,
            "email": email_to,
            "link": settings.FRONTEND_HOST,
        },
    )
    return EmailData(html_content=html_content, subject=subject)


RESET_TOKEN_PURPOSE = "password_reset"


def generate_password_reset_token(email: str, version: int = 0) -> str:
    """``ver`` is the account's token version at issue time. Resetting the
    password bumps it, so a used link, or one issued before a later password
    or email change, stops working."""
    delta = timedelta(hours=settings.EMAIL_RESET_TOKEN_EXPIRE_HOURS)
    now = datetime.now(UTC)
    expires = now + delta
    exp = expires.timestamp()
    encoded_jwt = jwt.encode(
        {
            "exp": exp,
            "nbf": now,
            "sub": email,
            "ver": version,
            "purpose": RESET_TOKEN_PURPOSE,
        },
        settings.SECRET_KEY,
        algorithm=security.ALGORITHM,
    )
    return encoded_jwt


def verify_password_reset_token(token: str) -> tuple[str, int] | None:
    """(email, token version) of a valid reset token, else None."""
    try:
        decoded_token = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[security.ALGORITHM]
        )
    except InvalidTokenError:
        return None
    version = decoded_token.get("ver")
    if (
        decoded_token.get("purpose") != RESET_TOKEN_PURPOSE
        or not isinstance(version, int)
        or "sub" not in decoded_token
    ):
        return None
    return str(decoded_token["sub"]), version
