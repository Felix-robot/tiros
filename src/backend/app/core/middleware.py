import json
import uuid
from collections.abc import Awaitable, Callable

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class RequestContextMiddleware:
    """Give every HTTP request a stable correlation id and return it to clients."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        supplied = headers.get(b"x-request-id", b"").decode("ascii", errors="ignore")
        request_id = supplied[:64] if supplied else uuid.uuid4().hex
        scope["request_id"] = request_id

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                response_headers["X-Request-ID"] = request_id
            await send(message)

        await self.app(scope, receive, send_with_request_id)


SendCallable = Callable[[Message], Awaitable[None]]


def problem_body(
    scope: Scope, *, status: int, code: str, detail: str
) -> dict[str, object]:
    """The same RFC 9457 envelope app.main's exception handlers produce."""
    return {
        "type": f"urn:problem:{code.lower()}",
        "title": detail,
        "status": status,
        "detail": detail,
        "code": code,
        "instance": scope.get("path", ""),
        "trace_id": scope.get("request_id"),
    }


async def send_problem(
    scope: Scope,
    send: Send,
    *,
    status: int,
    code: str,
    detail: str,
    headers: dict[str, str] | None = None,
) -> None:
    body = json.dumps(
        problem_body(scope, status=status, code=code, detail=detail),
        ensure_ascii=False,
    ).encode()
    raw_headers = [
        (b"content-type", b"application/problem+json"),
        (b"content-length", str(len(body)).encode()),
    ]
    for name, value in (headers or {}).items():
        raw_headers.append((name.lower().encode("latin-1"), value.encode("latin-1")))
    await send(
        {"type": "http.response.start", "status": status, "headers": raw_headers}
    )
    await send({"type": "http.response.body", "body": body})


PAYLOAD_TOO_LARGE = "请求内容太大"


class BodySizeLimitMiddleware:
    """Reject request bodies over ``max_bytes`` with 413 problem+json.

    Content-Length is checked up front; chunked or lying bodies are counted
    as they stream in. Paths under ``exempt_prefixes`` (media uploads, which
    enforce their own reserved size) pass through.
    """

    def __init__(
        self, app: ASGIApp, *, max_bytes: int, exempt_prefixes: tuple[str, ...] = ()
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.exempt_prefixes = exempt_prefixes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path", "").startswith(
            self.exempt_prefixes
        ):
            await self.app(scope, receive, send)
            return
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = 0
                if declared > self.max_bytes:
                    await send_problem(
                        scope,
                        send,
                        status=413,
                        code="PAYLOAD_TOO_LARGE",
                        detail=PAYLOAD_TOO_LARGE,
                        headers={"connection": "close"},
                    )
                    return
        received = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # FastAPI turns an HTTPException raised while reading the
                    # body into the response as is.
                    from fastapi import HTTPException

                    raise HTTPException(
                        status_code=413,
                        detail={
                            "code": "PAYLOAD_TOO_LARGE",
                            "message": PAYLOAD_TOO_LARGE,
                        },
                        headers={"connection": "close"},
                    )
            return message

        async def tracking_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except Exception:
            if received > self.max_bytes and not response_started:
                await send_problem(
                    scope,
                    send,
                    status=413,
                    code="PAYLOAD_TOO_LARGE",
                    detail=PAYLOAD_TOO_LARGE,
                    headers={"connection": "close"},
                )
                return
            raise


class SecurityHeadersMiddleware:
    """Security headers on every response, the CSP on HTML pages, and long
    cache lifetimes for the fingerprinted frontend files."""

    BASE_HEADERS = (
        (b"strict-transport-security", b"max-age=31536000"),
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
        (b"permissions-policy", b"camera=(self), microphone=(), geolocation=()"),
    )
    CACHE_RULES = (
        ("/assets/", "public, max-age=31536000, immutable"),
        ("/fonts/", "public, max-age=604800"),
        ("/vendor/", "public, max-age=604800"),
        # home-screen icons (frontend/public/icons, not fingerprinted): a day,
        # then revalidated, so a new icon reaches installs within a day
        ("/icons/", "public, max-age=86400"),
    )
    # Files that must be fresh on every load so a release is picked up at once
    # (frontend/src/lib/appUpdate.ts): the build id, the service worker, the
    # boot script. Pages (index.html) are no-store too, set below.
    FRESH = {
        "/version.json": "no-store",
        "/sw.js": "no-cache",
        "/boot.js": "no-cache",
        "/manifest.webmanifest": "no-cache",
    }

    def __init__(self, app: ASGIApp, *, content_security_policy: str) -> None:
        self.app = app
        self.csp = content_security_policy

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        cache_control = self.FRESH.get(path) or next(
            (value for prefix, value in self.CACHE_RULES if path.startswith(prefix)),
            None,
        )

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self.BASE_HEADERS:
                    key = name.decode()
                    if key not in headers:
                        headers[key] = value.decode()
                content_type = headers.get("content-type", "")
                if content_type.startswith("text/html"):
                    if self.csp:
                        headers["Content-Security-Policy"] = self.csp
                    if "cache-control" not in headers:
                        headers["Cache-Control"] = "no-store"
                if (
                    cache_control
                    and message.get("status") in (200, 304)
                    and not content_type.startswith("text/html")
                ):
                    headers["Cache-Control"] = cache_control
            await send(message)

        await self.app(scope, receive, send_with_headers)
