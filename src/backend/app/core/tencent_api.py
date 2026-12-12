"""Tencent Cloud API 3.0 calls signed with TC3-HMAC-SHA256 by hand (no SDK):
SES (mail codes), SMS (phone codes), TMS/IMS (内容安全).

Credentials: TENCENT_SECRET_ID/KEY, else the TENCENT_SES_SECRET_ID/KEY pair
(sub-user tiros-cos; it needs the CAM policies for each product it calls).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import settings


class TencentApiError(RuntimeError):
    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(f"tencent api: {code} {message}".strip())
        self.code = code


def credentials() -> tuple[str, str]:
    sid = settings.TENCENT_SECRET_ID or settings.TENCENT_SES_SECRET_ID or ""
    key_s = settings.TENCENT_SECRET_KEY or settings.TENCENT_SES_SECRET_KEY
    return sid, key_s.get_secret_value() if key_s else ""


def has_credentials() -> bool:
    sid, key = credentials()
    return bool(sid and key)


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode(), hashlib.sha256).digest()


def tc3_headers(
    *,
    service: str,
    host: str,
    action: str,
    version: str,
    region: str | None,
    payload: str,
    now: int,
    secret_id: str,
    secret_key: str,
) -> dict[str, str]:
    """Headers for one POST / JSON call (Tencent's TC3-HMAC-SHA256 guide)."""

    date = datetime.fromtimestamp(now, UTC).strftime("%Y-%m-%d")
    canonical = "\n".join(
        [
            "POST",
            "/",
            "",
            f"content-type:application/json; charset=utf-8\nhost:{host}\n",
            "content-type;host",
            hashlib.sha256(payload.encode()).hexdigest(),
        ]
    )
    scope = f"{date}/{service}/tc3_request"
    to_sign = "\n".join(
        [
            "TC3-HMAC-SHA256",
            str(now),
            scope,
            hashlib.sha256(canonical.encode()).hexdigest(),
        ]
    )
    k = _sign(("TC3" + secret_key).encode(), date)
    k = _sign(k, service)
    k = _sign(k, "tc3_request")
    signature = hmac.new(k, to_sign.encode(), hashlib.sha256).hexdigest()
    headers = {
        "Authorization": (
            f"TC3-HMAC-SHA256 Credential={secret_id}/{scope}, "
            f"SignedHeaders=content-type;host, Signature={signature}"
        ),
        "Content-Type": "application/json; charset=utf-8",
        "Host": host,
        "X-TC-Action": action,
        "X-TC-Timestamp": str(now),
        "X-TC-Version": version,
    }
    if region:
        headers["X-TC-Region"] = region
    return headers


def call(
    *,
    service: str,
    action: str,
    version: str,
    region: str | None,
    body: dict[str, Any],
    timeout: float = 10,
    secret_id: str | None = None,
    secret_key: str | None = None,
) -> dict[str, Any]:
    """POST one action; returns ``Response`` without the envelope, raises
    TencentApiError for an ``Error`` answer and httpx errors for transport."""

    if secret_id is None or secret_key is None:
        secret_id, secret_key = credentials()
    host = f"{service}.tencentcloudapi.com"
    payload = json.dumps(body, ensure_ascii=False)
    resp = httpx.post(
        f"https://{host}",
        content=payload.encode(),
        headers=tc3_headers(
            service=service,
            host=host,
            action=action,
            version=version,
            region=region,
            payload=payload,
            now=int(time.time()),
            secret_id=secret_id,
            secret_key=secret_key,
        ),
        timeout=timeout,
    )
    resp.raise_for_status()
    result = resp.json().get("Response", {})
    if "Error" in result:
        err = result["Error"]
        raise TencentApiError(str(err.get("Code")), str(err.get("Message") or ""))
    return result
