"""Send mail through the Gmail API (users.messages.send) with an OAuth
refresh token (MAIL_TRANSPORT=gmail_api).

The access token is cached in this process until shortly before it expires;
a 401 from the send call refreshes it once and retries. Failures raise
``GmailSendError``; log lines never contain tokens or secrets.
"""

import base64
import logging
import threading
import time

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
TIMEOUT_SECONDS = 15.0


class GmailSendError(RuntimeError):
    pass


_lock = threading.Lock()
_token: str | None = None
_token_expires = 0.0


def reset_token_cache() -> None:
    global _token, _token_expires
    with _lock:
        _token, _token_expires = None, 0.0


def _secret(value: object) -> str:
    getter = getattr(value, "get_secret_value", None)
    return str(getter() if getter else value or "")


def _access_token(*, force: bool = False) -> str:
    global _token, _token_expires
    with _lock:
        if not force and _token and time.monotonic() < _token_expires:
            return _token
        try:
            response = httpx.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": settings.GMAIL_CLIENT_ID or "",
                    "client_secret": _secret(settings.GMAIL_CLIENT_SECRET),
                    "refresh_token": _secret(settings.GMAIL_REFRESH_TOKEN),
                },
                timeout=TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as exc:
            logger.error("Gmail token refresh failed: %s", type(exc).__name__)
            raise GmailSendError("token refresh failed") from exc
        if response.status_code != 200:
            # Google's error code (e.g. invalid_grant) is safe to log.
            try:
                reason = str(response.json().get("error", ""))[:64]
            except ValueError:
                reason = ""
            logger.error(
                "Gmail token refresh failed: HTTP %s %s", response.status_code, reason
            )
            raise GmailSendError("token refresh failed")
        body = response.json()
        token = str(body.get("access_token") or "")
        if not token:
            logger.error("Gmail token refresh answered without access_token")
            raise GmailSendError("token refresh failed")
        lifetime = int(body.get("expires_in") or 3600)
        _token = token
        _token_expires = time.monotonic() + max(30, lifetime - 60)
        return token


def send_raw(mime: bytes) -> None:
    """Send one RFC 822 message; raises GmailSendError on failure."""

    raw = base64.urlsafe_b64encode(mime).decode().rstrip("=")
    for attempt in (0, 1):
        token = _access_token(force=attempt == 1)
        try:
            response = httpx.post(
                SEND_URL,
                json={"raw": raw},
                headers={"Authorization": f"Bearer {token}"},
                timeout=TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as exc:
            logger.error("Gmail send failed: %s", type(exc).__name__)
            raise GmailSendError("send failed") from exc
        if response.status_code == 401 and attempt == 0:
            continue
        if response.status_code // 100 != 2:
            logger.error("Gmail send failed: HTTP %s", response.status_code)
            raise GmailSendError(f"send failed: HTTP {response.status_code}")
        return
    raise GmailSendError("send failed: unauthorized")
