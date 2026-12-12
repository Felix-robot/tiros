from pathlib import Path

import sentry_sdk
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware

from app.api.main import api_router
from app.core.config import settings
from app.core.error_messages import chinese_detail
from app.core.middleware import (
    BodySizeLimitMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.security import ServerBusyError

FRONTEND_DIR = Path(__file__).parent / "frontend"


def custom_generate_unique_id(route: APIRoute) -> str:
    return f"{route.tags[0]}-{route.name}"


if settings.SENTRY_DSN and settings.FASTAPI_ENV != "development":
    sentry_sdk.init(dsn=str(settings.SENTRY_DSN), enable_tracing=True)

def docs_urls(environment: str | None) -> dict[str, str | None]:
    """Interactive docs and the runtime OpenAPI document only in development;
    the frontend SDK is generated from the committed frontend/openapi.json
    (scripts/generate-client.sh calls app.openapi() directly)."""

    dev = environment == "development"
    return {
        "openapi_url": f"{settings.API_V1_STR}/openapi.json" if dev else None,
        "docs_url": "/docs" if dev else None,
        "redoc_url": "/redoc" if dev else None,
    }


app = FastAPI(
    title=settings.PROJECT_NAME,
    generate_unique_id_function=custom_generate_unique_id,
    **docs_urls(settings.FASTAPI_ENV),
)


@app.exception_handler(HTTPException)
async def problem_details_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """RFC 9457-compatible error envelope shared with the generated client."""
    if isinstance(exc.detail, dict):
        code = str(exc.detail.get("code", "HTTP_ERROR"))
        detail = str(exc.detail.get("message", exc.detail.get("detail", code)))
        errors = exc.detail.get("errors")
    else:
        code = f"HTTP_{exc.status_code}"
        detail = str(exc.detail)
        errors = None
    detail = chinese_detail(code, detail)
    content = {
        "type": f"urn:problem:{code.lower()}",
        "title": detail,
        "status": exc.status_code,
        "detail": detail,
        "code": code,
        "instance": str(request.url.path),
        "trace_id": request.scope.get("request_id"),
    }
    if errors is not None:
        content["errors"] = errors
    return JSONResponse(
        status_code=exc.status_code,
        media_type="application/problem+json",
        content=content,
        headers=exc.headers,
    )


@app.exception_handler(RequestValidationError)
async def validation_problem_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = [
        {
            "field": ".".join(str(part) for part in error["loc"] if part != "body"),
            "code": error["type"],
            "message": error["msg"],
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        media_type="application/problem+json",
        content={
            "type": "urn:problem:validation_error",
            "title": "Request validation failed",
            "status": 422,
            "detail": "One or more fields are invalid",
            "code": "VALIDATION_ERROR",
            "errors": errors,
            "instance": str(request.url.path),
            "trace_id": request.scope.get("request_id"),
        },
    )


@app.exception_handler(ServerBusyError)
async def server_busy_handler(request: Request, exc: ServerBusyError) -> JSONResponse:
    del exc
    detail = "服务器繁忙，请稍后再试"
    return JSONResponse(
        status_code=503,
        media_type="application/problem+json",
        content={
            "type": "urn:problem:server_busy",
            "title": detail,
            "status": 503,
            "detail": detail,
            "code": "SERVER_BUSY",
            "instance": str(request.url.path),
            "trace_id": request.scope.get("request_id"),
        },
        headers={"Retry-After": "3"},
    )


# Middleware, listed from the innermost to the outermost (each add_middleware
# call wraps the ones before it).
app.add_middleware(
    BodySizeLimitMiddleware,
    max_bytes=settings.MAX_REQUEST_BODY_BYTES,
    # Uploads stream to disk and enforce their reserved size themselves.
    exempt_prefixes=(f"{settings.API_V1_STR}/media/uploads/",),
)
app.add_middleware(RequestContextMiddleware)
# Starlette skips text/event-stream, so SSE stays unbuffered.
app.add_middleware(GZipMiddleware, minimum_size=500, compresslevel=6)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.FRONTEND_HOST],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Sticker-Limit"],
)
app.add_middleware(
    SecurityHeadersMiddleware,
    content_security_policy=settings.CONTENT_SECURITY_POLICY,
)

app.include_router(api_router, prefix=settings.API_V1_STR)
if FRONTEND_DIR.exists():
    app.frontend("/", directory=FRONTEND_DIR)
