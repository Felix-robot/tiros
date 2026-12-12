"""Tencent Cloud SES (邮件推送) for verification codes: mainland mailboxes (QQ, 163,
school mail) get these in seconds, where Gmail mail sometimes lands late or in junk.

Template mail only (SES requires reviewed templates for API sends). Signed with
TC3-HMAC-SHA256 (app.core.tencent_api) so the backend needs no extra SDK. Used when
TENCENT_SES_TEMPLATE_ID is set; callers fall back to the normal transport on error.
"""

from __future__ import annotations

import json
import time

import httpx

from app.core.config import settings
from app.core.tencent_api import tc3_headers

HOST = "ses.tencentcloudapi.com"
SERVICE = "ses"
VERSION = "2020-10-02"


def enabled() -> bool:
    return bool(
        settings.TENCENT_SES_TEMPLATE_ID
        and settings.TENCENT_SES_FROM
        and settings.TENCENT_SES_SECRET_ID
        and settings.TENCENT_SES_SECRET_KEY
        and settings.TENCENT_SES_SECRET_KEY.get_secret_value()
    )


def _headers(action: str, payload: str, now: int) -> dict[str, str]:
    secret_key = (
        settings.TENCENT_SES_SECRET_KEY.get_secret_value()
        if settings.TENCENT_SES_SECRET_KEY
        else ""
    )
    return tc3_headers(
        service=SERVICE,
        host=HOST,
        action=action,
        version=VERSION,
        region=settings.TENCENT_SES_REGION,
        payload=payload,
        now=now,
        secret_id=settings.TENCENT_SES_SECRET_ID or "",
        secret_key=secret_key,
    )


def send_code(email_to: str, subject: str, data: dict[str, str]) -> None:
    """Send one templated mail; raises on any failure (caller falls back)."""

    body = {
        "FromEmailAddress": settings.TENCENT_SES_FROM,
        "Destination": [email_to],
        "Subject": subject,
        "Template": {
            "TemplateID": int(settings.TENCENT_SES_TEMPLATE_ID or 0),
            "TemplateData": json.dumps(data, ensure_ascii=False),
        },
        "TriggerType": 1,
    }
    payload = json.dumps(body, ensure_ascii=False)
    resp = httpx.post(
        f"https://{HOST}",
        content=payload.encode(),
        headers=_headers("SendEmail", payload, int(time.time())),
        timeout=10,
    )
    resp.raise_for_status()
    result = resp.json().get("Response", {})
    if "Error" in result:
        raise RuntimeError(f"tencent ses: {result['Error'].get('Code')}")
