"""Launch hardening from the 2026-12-11 security review: one or more tests per
item (numbers match the review)."""

import hashlib
import io
import logging
import struct
import threading
import time
import uuid
import zlib
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import update as sa_update
from sqlmodel import Session, col, select
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse
from starlette.routing import Route

from app import crud
from app.agent.models import (
    AgentMessage,
    AgentRun,
    AgentSession,
    DemandRequest,
    MemoryItem,
    MemoryProposal,
    Offer,
    OutboxEvent,
    PaShare,
    Profile,
    utc_now,
)
from app.agent.quota import USER_DAILY_LIMIT_MESSAGE
from app.agent.schemas import ProfilePatchArgs, ProposeMemoryChangesArgs
from app.agent.tools import (
    ProposeMemoryChangesTool,
    ProposeProfilePatchTool,
    ToolContext,
)
from app.content.media import MediaObject, PostMedia, media_file_path
from app.content.models import Comment, Post
from app.content.profiles import PublicProfileTag
from app.core import security
from app.core.config import settings
from app.core.db import engine
from app.core.middleware import SecurityHeadersMiddleware
from app.core.ratelimit import client_ip, reset_memory_counters, stream_slots
from app.main import app, docs_urls
from app.marketplace.service import get_or_create_profile
from app.messaging.models import CommunityMessage
from app.models import User, UserAccessLog, UserCreate
from app.persona.models import ProfileInsight
from app.research.models import WebSearchUsage
from app.research.service import (
    _reserve_usage,
    local_day,
    searches_used_today_globally,
)
from app.users_cleanup import prune_access_log, run_retention
from app.utils import generate_password_reset_token
from tests.community.test_communities import authenticated_user, create_community
from tests.content.test_content_api import create_post as content_post
from tests.messaging.test_messaging import messaging_fixture
from tests.tiros.test_invite_codes import code_of, join
from tests.utils.user import user_authentication_headers
from tests.utils.utils import random_email, random_lower_string

API = settings.API_V1_STR
PUBLIC_IP = "11.22.33.44"  # documentation ranges count as private
REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def limits_on(monkeypatch: pytest.MonkeyPatch) -> Generator[None]:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    reset_memory_counters()
    yield
    reset_memory_counters()


@pytest.fixture(scope="module", autouse=True)
def settle_outbox() -> Generator[None]:
    """This module writes well over 100 outbox events. Mark them published
    afterwards so a later module's publisher test (which takes the oldest
    100 pending events) still sees its own event."""
    started = utc_now()
    yield
    with Session(engine) as session:
        session.execute(
            sa_update(OutboxEvent)
            .where(
                col(OutboxEvent.status) == "PENDING",
                col(OutboxEvent.created_at) >= started,
            )
            .values(status="PUBLISHED", published_at=utc_now())
        )
        session.commit()


@pytest.fixture
def media_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(settings, "MEDIA_ROOT", str(tmp_path))
    return tmp_path


def create_post(
    client: TestClient, headers: dict[str, str], **overrides: Any
) -> dict[str, Any]:
    """Posts without hashtags, so later topic-feed tests only see their own."""
    overrides.setdefault("body", "安全加固测试帖")
    return content_post(client, headers, **overrides)  # type: ignore[return-value]


def from_ip(ip: str = PUBLIC_IP) -> TestClient:
    """A client whose requests come from a public address."""
    return TestClient(app, client=(ip, 50000))


def code(response: httpx.Response) -> str:
    return str(response.json()["code"])


def user_with_password(
    client: TestClient, db: Session
) -> tuple[User, str, dict[str, str]]:
    email, password = random_email(), random_lower_string()
    user = crud.create_user(
        session=db, user_create=UserCreate(email=email, password=password)
    )
    return (
        user,
        password,
        user_authentication_headers(client=client, email=email, password=password),
    )


def signup_payload(email: str, password: str) -> dict[str, object]:
    return {
        "email": email,
        "password": password,
        "terms_version": "2026-12-01",
        "cross_border_consent": True,
    }


def me_id(client: TestClient, headers: dict[str, str]) -> uuid.UUID:
    return uuid.UUID(client.get(f"{API}/users/me", headers=headers).json()["id"])


def agent_session(client: TestClient, headers: dict[str, str]) -> str:
    created = client.post(f"{API}/agent/sessions", headers=headers, json={"title": "t"})
    assert created.status_code == 201, created.text
    return str(created.json()["id"])


def start_run(
    client: TestClient,
    headers: dict[str, str],
    session_id: str,
    text: str = "你好",
    **extra: object,
) -> httpx.Response:
    return client.post(
        f"{API}/agent/sessions/{session_id}/runs",
        headers=headers,
        json={
            "message": {"client_message_id": str(uuid.uuid4()), "content": text},
            **extra,
        },
    )


def reserve_and_put(
    client: TestClient,
    headers: dict[str, str],
    data: bytes,
    mime_type: str,
    purpose: str = "POST_IMAGE",
    filename: str = "file",
) -> httpx.Response:
    reserved = client.post(
        f"{API}/media/uploads",
        headers=headers,
        json={
            "filename": filename,
            "mime_type": mime_type,
            "purpose": purpose,
            "size_bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
        },
    )
    assert reserved.status_code == 201, reserved.text
    response = client.put(
        f"{API}/media/uploads/{reserved.json()['id']}",
        headers={
            **headers,
            "X-Upload-Token": reserved.json()["upload_token"],
            "Content-Type": mime_type,
        },
        content=data,
    )
    response.headers["x-media-id"] = reserved.json()["id"]
    return response


def encoded(size: tuple[int, int], fmt: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, (40, 90, 200)).save(buffer, format=fmt)
    return buffer.getvalue()


# 1. Password hashing --------------------------------------------------------


def test_password_hash_parameters_and_dummy_hash() -> None:
    prefix = "$argon2id$v=19$m=19456,t=2,p=1$"
    assert security.get_password_hash("correct horse battery").startswith(prefix)
    assert crud.DUMMY_HASH.startswith(prefix)


def test_login_rehashes_old_argon2_parameters(client: TestClient, db: Session) -> None:
    from pwdlib.hashers.argon2 import Argon2Hasher

    user, password, _ = user_with_password(client, db)
    user.hashed_password = Argon2Hasher().hash(
        password
    )  # pwdlib defaults: 64 MiB, t=3, p=4
    db.add(user)
    db.commit()
    login = client.post(
        f"{API}/login/access-token", data={"username": user.email, "password": password}
    )
    assert login.status_code == 200
    db.refresh(user)
    assert user.hashed_password.startswith("$argon2id$v=19$m=19456,t=2,p=1$")


def test_password_hashing_runs_at_most_two_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = threading.Lock()
    running = 0
    peak = 0
    hashed_on: set[str] = set()

    class SlowHasher:
        def hash(self, password: str) -> str:
            nonlocal running, peak
            with lock:
                running += 1
                peak = max(peak, running)
                hashed_on.add(threading.current_thread().name)
            time.sleep(0.05)
            with lock:
                running -= 1
            return "hashed"

    monkeypatch.setattr(security, "password_hash", SlowHasher())
    threads = [
        threading.Thread(target=security.get_password_hash, args=("x",))
        for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert peak == settings.PASSWORD_HASH_CONCURRENCY == 2
    # Only the two dedicated threads ever hash (and keep Argon2 buffers in
    # their malloc arenas), however many request threads ask.
    assert len(hashed_on) <= 2
    assert all(name.startswith("password-hash") for name in hashed_on)


def test_busy_password_hashing_answers_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "PASSWORD_HASH_WAIT_SECONDS", 0.05)
    held = [security._hash_slots.acquire(timeout=5) for _ in range(2)]
    assert all(held)
    try:
        login = client.post(
            f"{API}/login/access-token",
            data={"username": random_email(), "password": "whatever-1"},
        )
    finally:
        for _ in held:
            security._hash_slots.release()
    assert login.status_code == 503
    assert code(login) == "SERVER_BUSY"
    assert login.json()["detail"] == "服务器繁忙，请稍后再试"
    assert login.headers["retry-after"]


# 2. Images ------------------------------------------------------------------


@pytest.mark.usefixtures("media_root")
def test_large_images_are_stored_at_most_2048_px(
    client: TestClient, db: Session
) -> None:
    _, headers = authenticated_user(client, db)
    for size, fmt, mime in (
        ((4000, 3000), "JPEG", "image/jpeg"),
        ((2500, 2000), "PNG", "image/png"),
    ):
        uploaded = reserve_and_put(client, headers, encoded(size, fmt), mime)
        assert uploaded.status_code == 204, uploaded.text
        stored = media_file_path(uuid.UUID(uploaded.headers["x-media-id"]))
        with Image.open(stored) as image:
            assert max(image.size) == 2048
            assert image.format == fmt


@pytest.mark.usefixtures("media_root")
def test_huge_non_jpeg_images_are_refused(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    # 3000 x 3000 = 9 M pixels: over MEDIA_IMAGE_MAX_PIXELS for formats that
    # cannot be decoded at a reduced size.
    refused = reserve_and_put(
        client, headers, encoded((3000, 3000), "PNG"), "image/png"
    )
    assert refused.status_code == 415
    assert code(refused) == "MEDIA_INVALID_IMAGE"


@pytest.mark.usefixtures("media_root")
def test_image_processing_is_bounded(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import media as media_routes

    _, headers = authenticated_user(client, db)
    monkeypatch.setattr(settings, "MEDIA_IMAGE_WAIT_SECONDS", 0.05)
    assert media_routes._image_slots.acquire(timeout=5)
    try:
        busy = reserve_and_put(client, headers, encoded((64, 64), "PNG"), "image/png")
    finally:
        media_routes._image_slots.release()
    assert busy.status_code == 503 and code(busy) == "SERVER_BUSY"


@pytest.mark.usefixtures("media_root")
def test_upload_gives_back_the_request_connection_while_processing(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import media as media_routes

    user, headers = authenticated_user(client, db)
    seen: list[int] = []
    original = media_routes.reencode_image

    def recording(*args: Any, **kwargs: Any) -> Any:
        seen.append(engine.pool.checkedout())  # type: ignore[attr-defined]
        return original(*args, **kwargs)

    monkeypatch.setattr(media_routes, "reencode_image", recording)
    baseline = engine.pool.checkedout()  # type: ignore[attr-defined]
    stored = reserve_and_put(client, headers, encoded((16, 16), "PNG"), "image/png")
    assert stored.status_code == 204
    assert seen and max(seen) <= baseline

    # An upload that passed the first check but finishes after another upload
    # of the same reservation is refused when it stores.
    def finished_meanwhile(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        with Session(engine) as other:
            for item in other.exec(
                select(MediaObject).where(
                    MediaObject.owner_id == user.id, MediaObject.status == "RESERVED"
                )
            ).all():
                item.status = "READY"
                other.add(item)
            other.commit()
        return result

    monkeypatch.setattr(media_routes, "reencode_image", finished_meanwhile)
    late = reserve_and_put(client, headers, encoded((16, 16), "PNG"), "image/png")
    assert late.status_code == 409 and code(late) == "MEDIA_UPLOAD_EXPIRED"


# 3. Event streams -----------------------------------------------------------


def record_pool_during_polls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    from app.api import sse

    seen: list[int] = []
    original = sse.run_in_threadpool

    async def recording(func: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(engine.pool.checkedout())  # type: ignore[attr-defined]
        return await original(func, *args, **kwargs)

    monkeypatch.setattr(sse, "run_in_threadpool", recording)
    return seen


def test_event_streams_give_back_the_request_connection(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, member_headers, _, _, room_id = messaging_fixture(client, db)
    sent = client.post(
        f"{API}/rooms/{room_id}/messages",
        headers=member_headers,
        json={"client_message_id": str(uuid.uuid4()), "content": "hi"},
    )
    assert sent.status_code == 201
    session_id = agent_session(client, member_headers)
    run = start_run(client, member_headers, session_id)
    assert run.status_code == 202
    seen = record_pool_during_polls(monkeypatch)
    baseline = engine.pool.checkedout()  # type: ignore[attr-defined]
    room = client.get(
        f"{API}/rooms/{room_id}/events?follow=false", headers=member_headers
    )
    assert room.status_code == 200 and "event: message.created" in room.text
    run_events = client.get(
        f"{API}/agent/runs/{run.json()['id']}/events", headers=member_headers
    )
    assert run_events.status_code == 200
    # Polls run while no connection of the request is held.
    assert seen and max(seen) <= baseline


def test_streams_per_user_are_capped(client: TestClient, db: Session) -> None:
    _, member_headers, _, _, room_id = messaging_fixture(client, db)
    user_id = me_id(client, member_headers)
    slots = stream_slots()
    stores = [slots.acquire(user_id) for _ in range(settings.SSE_MAX_STREAMS_PER_USER)]
    assert all(stores)
    try:
        refused = client.get(
            f"{API}/rooms/{room_id}/events?follow=false", headers=member_headers
        )
    finally:
        for store in stores:
            assert store is not None
            slots.release(user_id, store)
    assert refused.status_code == 429
    assert code(refused) == "TOO_MANY_STREAMS" and refused.headers["retry-after"]
    allowed = client.get(
        f"{API}/rooms/{room_id}/events?follow=false", headers=member_headers
    )
    assert allowed.status_code == 200
    assert slots.open_count(user_id) == 0


def test_room_stream_ends_when_idle_and_resumes_from_last_event_id(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "SSE_ROOM_IDLE_SECONDS", 0.5)
    _, member_headers, _, _, room_id = messaging_fixture(client, db)
    url = f"{API}/rooms/{room_id}/events"

    def send(text: str) -> None:
        assert (
            client.post(
                f"{API}/rooms/{room_id}/messages",
                headers=member_headers,
                json={"client_message_id": str(uuid.uuid4()), "content": text},
            ).status_code
            == 201
        )

    def ids(text: str) -> list[int]:
        return [int(line[4:]) for line in text.splitlines() if line.startswith("id: ")]

    send("one")
    started = time.monotonic()
    first = client.get(url, headers=member_headers)  # follow=true: ends when idle
    assert first.status_code == 200 and time.monotonic() - started < 10
    last = ids(first.text)[-1]
    send("two")
    again = client.get(url, headers={**member_headers, "Last-Event-ID": str(last)})
    assert again.status_code == 200
    assert ids(again.text) and min(ids(again.text)) > last


def test_postgres_pool_settings() -> None:
    assert (
        settings.DB_POOL_SIZE,
        settings.DB_MAX_OVERFLOW,
        settings.DB_POOL_TIMEOUT,
    ) == (10, 10, 10)


# 4. Rate limits ---------------------------------------------------------------


@pytest.mark.usefixtures("limits_on")
def test_login_failures_are_limited_per_email(client: TestClient, db: Session) -> None:
    user, password, _ = user_with_password(client, db)
    url = f"{API}/login/access-token"
    for _ in range(10):
        assert (
            client.post(
                url, data={"username": user.email, "password": "wrong-one"}
            ).status_code
            == 400
        )
    blocked = client.post(url, data={"username": user.email, "password": password})
    assert blocked.status_code == 429
    assert code(blocked) == "RATE_LIMITED"
    assert blocked.json()["detail"] == "操作太频繁，请稍后再试"
    assert int(blocked.headers["retry-after"]) > 0


@pytest.mark.usefixtures("limits_on")
def test_successful_logins_do_not_count(client: TestClient, db: Session) -> None:
    user, password, _ = user_with_password(client, db)
    for _ in range(12):
        ok = client.post(
            f"{API}/login/access-token",
            data={"username": user.email, "password": password},
        )
        assert ok.status_code == 200


@pytest.mark.usefixtures("limits_on")
def test_login_failures_are_limited_per_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_LOGIN_PER_IP", "3/60")
    remote = from_ip("11.22.33.40")
    url = f"{API}/login/access-token"
    for _ in range(3):
        assert (
            remote.post(
                url, data={"username": random_email(), "password": "x-wrong-1"}
            ).status_code
            == 400
        )
    blocked = remote.post(
        url, data={"username": random_email(), "password": "x-wrong-1"}
    )
    assert blocked.status_code == 429 and code(blocked) == "RATE_LIMITED"
    # Another address is not affected.
    other = from_ip("11.22.33.41").post(
        url, data={"username": random_email(), "password": "x"}
    )
    assert other.status_code == 400


@pytest.mark.usefixtures("limits_on")
def test_signup_recovery_and_reset_are_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "RATE_LIMIT_SIGNUP_PER_IP", "2/600")
    monkeypatch.setattr(settings, "RATE_LIMIT_RESET_PASSWORD_PER_IP", "1/3600")
    remote = from_ip("11.22.33.42")
    for _ in range(2):
        signed = remote.post(
            f"{API}/users/signup",
            json=signup_payload(random_email(), random_lower_string()),
        )
        assert signed.status_code == 200, signed.text
    assert (
        remote.post(
            f"{API}/users/signup",
            json=signup_payload(random_email(), random_lower_string()),
        ).status_code
        == 429
    )

    email = random_email()
    for _ in range(3):
        assert remote.post(f"{API}/password-recovery/{email}").status_code == 200
    assert remote.post(f"{API}/password-recovery/{email}").status_code == 429

    body = {"token": "invalid", "new_password": "a-new-password"}
    assert remote.post(f"{API}/reset-password/", json=body).status_code == 400
    assert remote.post(f"{API}/reset-password/", json=body).status_code == 429


@pytest.mark.usefixtures("limits_on")
def test_user_actions_are_limited(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in (
        "MESSAGES",
        "POSTS",
        "COMMENTS",
        "FOLLOWS",
        "REPORTS",
        "AGENT_RUNS",
        "MATCH_RUNS",
    ):
        monkeypatch.setattr(settings, f"RATE_LIMIT_{name}_PER_USER", "1/600")
    _, headers, _, _, room_id = messaging_fixture(client, db)
    random_id = uuid.uuid4()

    def send_group() -> httpx.Response:
        return client.post(
            f"{API}/rooms/{room_id}/messages",
            headers=headers,
            json={"client_message_id": str(uuid.uuid4()), "content": "hi"},
        )

    assert send_group().status_code == 201
    assert send_group().status_code == 429
    # Group messages, direct messages and connection messages share one budget.
    assert (
        client.post(
            f"{API}/conversations/{random_id}/messages",
            headers=headers,
            json={"client_message_id": str(uuid.uuid4()), "content": "hi"},
        ).status_code
        == 429
    )
    assert (
        client.post(
            f"{API}/connections/{random_id}/messages",
            headers=headers,
            json={"client_message_id": str(uuid.uuid4()), "body": "hi"},
        ).status_code
        == 429
    )

    first_post = {
        "client_post_id": str(uuid.uuid4()),
        "body": "第一条",
        "visibility": "PUBLIC",
    }
    created = client.post(f"{API}/posts", headers=headers, json=first_post)
    assert created.status_code == 201
    assert client.post(
        f"{API}/posts", headers=headers, json=first_post
    ).status_code in (200, 201)
    assert (
        client.post(
            f"{API}/posts",
            headers=headers,
            json={**first_post, "client_post_id": str(uuid.uuid4())},
        ).status_code
        == 429
    )

    comment_url = f"{API}/posts/{created.json()['id']}/comments"
    assert (
        client.post(
            comment_url,
            headers=headers,
            json={"client_comment_id": str(uuid.uuid4()), "body": "一"},
        ).status_code
        == 201
    )
    assert (
        client.post(
            comment_url,
            headers=headers,
            json={"client_comment_id": str(uuid.uuid4()), "body": "二"},
        ).status_code
        == 429
    )

    assert (
        client.put(f"{API}/users/{random_id}/follow", headers=headers).status_code
        == 404
    )
    assert (
        client.put(f"{API}/users/{random_id}/follow", headers=headers).status_code
        == 429
    )

    report = {"reason_code": "SPAM", "details": "x"}
    assert (
        client.post(
            f"{API}/posts/{random_id}/reports", headers=headers, json=report
        ).status_code
        != 429
    )
    assert (
        client.post(
            f"{API}/comments/{random_id}/reports", headers=headers, json=report
        ).status_code
        == 429
    )

    session_id = agent_session(client, headers)
    assert start_run(client, headers, session_id).status_code == 202
    assert start_run(client, headers, session_id).status_code == 429

    match_headers = {**headers, "Idempotency-Key": str(uuid.uuid4())}
    assert (
        client.post(
            f"{API}/requests/{random_id}/match-runs", headers=match_headers
        ).status_code
        != 429
    )
    assert (
        client.post(
            f"{API}/requests/{random_id}/match-runs", headers=match_headers
        ).status_code
        == 429
    )


def test_rate_limits_are_off_in_the_suite_by_default() -> None:
    assert settings.RATE_LIMIT_ENABLED is False


# 5. Model spend -------------------------------------------------------------


def test_daily_agent_runs_are_capped(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "AGENT_DAILY_RUNS_PER_USER", 2)
    _, headers = authenticated_user(client, db)
    session_id = agent_session(client, headers)
    first_id = str(uuid.uuid4())
    payload = {"message": {"client_message_id": first_id, "content": "你好"}}
    url = f"{API}/agent/sessions/{session_id}/runs"
    assert client.post(url, headers=headers, json=payload).status_code == 202
    assert start_run(client, headers, session_id).status_code == 202
    capped = start_run(client, headers, session_id)
    assert capped.status_code == 429
    assert code(capped) == "DAILY_LIMIT_REACHED"
    assert capped.json()["detail"] == USER_DAILY_LIMIT_MESSAGE
    assert int(capped.headers["retry-after"]) > 0
    # Replaying an already-sent message is not a new run.
    assert client.post(url, headers=headers, json=payload).status_code == 202


def test_daily_tokens_are_capped_per_user_and_globally(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(settings, "AGENT_DAILY_TOKENS_PER_USER", 400_000)
    user, headers = authenticated_user(client, db)
    session_id = agent_session(client, headers)
    db.add(
        AgentRun(
            session_id=uuid.UUID(session_id),
            user_id=user.id,
            status="COMPLETED",
            input_tokens=300_000,
            output_tokens=100_000,
        )
    )
    db.commit()
    capped = start_run(client, headers, session_id)
    assert capped.status_code == 429 and code(capped) == "DAILY_LIMIT_REACHED"

    _, other_headers = authenticated_user(client, db)
    monkeypatch.setattr(settings, "AGENT_DAILY_TOKENS_GLOBAL", 1)
    with caplog.at_level(logging.ERROR, logger="app.agent.quota"):
        paused = start_run(client, other_headers, agent_session(client, other_headers))
    assert paused.status_code == 503
    assert code(paused) == "AI_DAILY_BUDGET_EXHAUSTED"
    assert paused.json()["detail"] == "今天的 AI 用量已达上限，请明天再试"
    assert "Global daily AI token budget exhausted" in caplog.text


def test_web_search_limits(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert settings.WEB_SEARCH_DAILY_LIMIT == 5
    user, headers = authenticated_user(client, db)
    db.add(WebSearchUsage(user_id=user.id, usage_day=local_day(), status="completed"))
    db.commit()
    monkeypatch.setattr(
        settings, "WEB_SEARCH_GLOBAL_DAILY_LIMIT", searches_used_today_globally(db)
    )
    quota = client.get(f"{API}/web-research/quota", headers=headers).json()
    assert quota["used"] == 1 and quota["remaining"] == 0
    assert _reserve_usage(db, user.id, None, 1) is None
    monkeypatch.setattr(settings, "WEB_SEARCH_GLOBAL_DAILY_LIMIT", 1_000_000)
    reserved = _reserve_usage(db, user.id, None, 1)
    assert reserved is not None


# 6, 7. Sessions and tokens ---------------------------------------------------


def test_sign_out_everywhere_revokes_all_tokens(
    client: TestClient, db: Session
) -> None:
    user, password, headers = user_with_password(client, db)
    other_device = user_authentication_headers(
        client=client, email=user.email, password=password
    )
    me = f"{API}/users/me"
    assert (
        client.post(f"{API}/users/me/sessions:revoke", headers=headers).status_code
        == 204
    )
    for stale in (headers, other_device):
        rejected = client.get(me, headers=stale)
        assert rejected.status_code == 401 and code(rejected) == "TOKEN_REVOKED"
    fresh = user_authentication_headers(
        client=client, email=user.email, password=password
    )
    assert client.get(me, headers=fresh).status_code == 200


def test_reset_links_are_short_lived_and_single_use(
    client: TestClient, db: Session
) -> None:
    user, _, headers = user_with_password(client, db)
    token = generate_password_reset_token(email=user.email, version=user.token_version)
    claims = jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
    assert claims["exp"] - datetime.now(UTC).timestamp() <= 3600 + 5
    url = f"{API}/reset-password/"
    assert (
        client.post(
            url, json={"token": token, "new_password": "first-new-pass"}
        ).status_code
        == 200
    )
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401
    reused = client.post(url, json={"token": token, "new_password": "second-new-pass"})
    assert reused.status_code == 400 and reused.json()["detail"] == "链接无效或已过期"


def test_reset_link_dies_after_password_change(client: TestClient, db: Session) -> None:
    user, password, headers = user_with_password(client, db)
    token = generate_password_reset_token(email=user.email, version=user.token_version)
    changed = client.patch(
        f"{API}/users/me/password",
        headers=headers,
        json={"current_password": password, "new_password": "changed-pass-1"},
    )
    assert changed.status_code == 200
    stale = client.post(
        f"{API}/reset-password/", json={"token": token, "new_password": "x-new-pass"}
    )
    assert stale.status_code == 400


def test_admin_password_change_revokes_tokens(
    client: TestClient, db: Session, superuser_token_headers: dict[str, str]
) -> None:
    user, _, headers = user_with_password(client, db)
    updated = client.patch(
        f"{API}/users/{user.id}",
        headers=superuser_token_headers,
        json={"password": "admin-set-pass-1"},
    )
    assert updated.status_code == 200
    assert client.get(f"{API}/users/me", headers=headers).status_code == 401


# 8. Tags strangers may see ----------------------------------------------------


def test_strangers_see_only_featured_tags(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    _, stranger_headers = authenticated_user(client, db)
    _, mate_headers = authenticated_user(client, db)
    handle = "tags" + uuid.uuid4().hex[:10]
    profile = client.put(
        f"{API}/profiles/me/public",
        headers=owner_headers,
        json={
            "handle": handle,
            "display_name": "Tag owner",
            "visibility": "PUBLIC",
            "search_visible": True,
        },
    )
    assert profile.status_code == 200, profile.text
    tags = ["阿尔法", "贝塔", "伽马", "德尔塔", "艾普西隆"]
    version = client.get(f"{API}/profiles/me/tags", headers=owner_headers).json()[
        "version"
    ]
    saved = client.put(
        f"{API}/profiles/me/tags",
        headers={**owner_headers, "If-Match": f'"{version}"'},
        json={"tags": tags, "featured": ["德尔塔"]},
    )
    assert saved.status_code == 200, saved.text
    community_id = str(create_community(client, owner_headers)["id"])
    assert (
        join(
            client, mate_headers, code_of(client, owner_headers, community_id)["code"]
        ).status_code
        == 200
    )

    def shown(headers: dict[str, str]) -> list[str]:
        page = client.get(f"{API}/profiles/{handle}", headers=headers)
        assert page.status_code == 200
        return [tag["text"] for tag in page.json()["tags"]]

    assert shown(stranger_headers) == ["德尔塔", "阿尔法", "贝塔"]
    assert sorted(shown(mate_headers)) == sorted(tags)
    assert sorted(shown(owner_headers)) == sorted(tags)
    found = client.get(
        f"{API}/search/people", headers=stranger_headers, params={"q": handle}
    ).json()
    assert [tag["text"] for tag in found[0]["tags"]] == ["德尔塔", "阿尔法", "贝塔"]

    version = client.get(f"{API}/profiles/me/tags", headers=owner_headers).json()[
        "version"
    ]
    client.put(
        f"{API}/profiles/me/tags",
        headers={**owner_headers, "If-Match": f'"{version}"'},
        json={"tags": tags, "featured": []},
    )
    assert shown(stranger_headers) == ["阿尔法", "贝塔", "伽马"]


# 9. Size limits ---------------------------------------------------------------


def test_client_json_is_limited_to_16_kb(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    big = {"blob": "x" * 17_000}
    message = client.post(
        f"{API}/rooms/{uuid.uuid4()}/messages",
        headers=headers,
        json={
            "client_message_id": str(uuid.uuid4()),
            "content": "hi",
            "content_json": big,
        },
    )
    assert message.status_code == 422
    run = start_run(client, headers, str(uuid.uuid4()), client_context=big)
    assert run.status_code == 422
    small = start_run(
        client,
        headers,
        agent_session(client, headers),
        client_context={"blob": "x" * 1000},
    )
    assert small.status_code == 202


def test_request_bodies_over_1_mb_are_refused(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    body = b'{"body": "' + b"x" * (1024 * 1024) + b'"}'
    declared = client.post(
        f"{API}/posts",
        headers={**headers, "Content-Type": "application/json"},
        content=body,
    )
    assert declared.status_code == 413
    assert code(declared) == "PAYLOAD_TOO_LARGE"

    def chunks() -> Generator[bytes]:
        for start in range(0, len(body), 64 * 1024):
            yield body[start : start + 64 * 1024]

    streamed = client.post(
        f"{API}/posts",
        headers={**headers, "Content-Type": "application/json"},
        content=chunks(),
    )
    assert streamed.status_code == 413
    # Uploads have their own reserved-size checks and are not cut off here.
    upload = client.put(
        f"{API}/media/uploads/{uuid.uuid4()}",
        headers={**headers, "X-Upload-Token": "x", "Content-Type": "image/png"},
        content=body,
    )
    assert upload.status_code == 404


# 10. Headers ------------------------------------------------------------------


def test_security_headers_and_gzip(client: TestClient) -> None:
    response = client.get(f"{API}/utils/health-check/")
    assert response.headers["strict-transport-security"] == "max-age=31536000"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert (
        response.headers["permissions-policy"]
        == "camera=(self), microphone=(), geolocation=()"
    )
    assert "content-security-policy" not in response.headers
    big = client.get(f"{API}/openapi.json", headers={"Accept-Encoding": "gzip"})
    assert big.headers["content-encoding"] == "gzip"


def test_html_gets_csp_and_static_files_get_cache_lifetimes() -> None:
    async def page(_request: Request) -> HTMLResponse:
        return HTMLResponse("<html></html>")

    async def asset(_request: Request) -> PlainTextResponse:
        return PlainTextResponse("x", media_type="application/javascript")

    inner = Starlette(
        routes=[
            Route("/", page),
            Route("/assets/app.js", asset),
            Route("/fonts/a.woff2", asset),
            Route("/vendor/v.js", asset),
            Route("/version.json", asset),
            Route("/sw.js", asset),
            Route("/boot.js", asset),
        ]
    )
    wrapped = TestClient(
        SecurityHeadersMiddleware(
            inner, content_security_policy=settings.CONTENT_SECURITY_POLICY
        )
    )
    html = wrapped.get("/")
    assert html.headers["content-security-policy"] == settings.CONTENT_SECURITY_POLICY
    # Google sign-in: only Google's GSI script, iframe, style and requests
    csp = settings.CONTENT_SECURITY_POLICY
    assert "script-src 'self' https://tiros-static" in csp
    assert "https://accounts.google.com/gsi/client;" in csp
    assert "frame-src https://accounts.google.com/gsi/;" in csp
    assert "https://accounts.google.com/gsi/style;" in csp
    assert "frame-ancestors 'none'" in csp
    # pages and the release id are never cached, so an open tab notices a release
    assert html.headers["cache-control"] == "no-store"
    assert wrapped.get("/version.json").headers["cache-control"] == "no-store"
    assert wrapped.get("/sw.js").headers["cache-control"] == "no-cache"
    assert wrapped.get("/boot.js").headers["cache-control"] == "no-cache"
    assert (
        wrapped.get("/assets/app.js").headers["cache-control"]
        == "public, max-age=31536000, immutable"
    )
    assert (
        wrapped.get("/fonts/a.woff2").headers["cache-control"]
        == "public, max-age=604800"
    )
    assert (
        wrapped.get("/vendor/v.js").headers["cache-control"] == "public, max-age=604800"
    )
    assert "content-security-policy" not in wrapped.get("/vendor/v.js").headers


def test_event_streams_are_not_gzipped(client: TestClient, db: Session) -> None:
    _, member_headers, _, _, room_id = messaging_fixture(client, db)
    for index in range(30):
        client.post(
            f"{API}/rooms/{room_id}/messages",
            headers=member_headers,
            json={
                "client_message_id": str(uuid.uuid4()),
                "content": f"消息 {index} " * 5,
            },
        )
    events = client.get(
        f"{API}/rooms/{room_id}/events?follow=false",
        headers={**member_headers, "Accept-Encoding": "gzip"},
    )
    assert events.status_code == 200 and len(events.content) > 1024
    assert "content-encoding" not in events.headers
    # GZipMiddleware sends the headers only with the first body chunk; the
    # stream's opening comment makes that happen at once, even when quiet.
    assert events.text.startswith(": open\n\n")


# 11. Account deletion ---------------------------------------------------------


def test_deactivation_removes_personal_data(client: TestClient, db: Session) -> None:
    user, headers = authenticated_user(client, db)
    _, other_headers = authenticated_user(client, db)
    uid = user.id
    persona = get_or_create_profile(db, uid)
    persona.cards = {"doing": {"status": "探索方向"}}
    persona.tags = ["机器人", "强化学习"]
    persona.featured_tags = ["机器人"]
    persona.headline = "headline"
    persona.bio = "bio"
    db.add(persona)
    db.add(PublicProfileTag(user_id=uid, text="机器人", normalized_tag="机器人"))
    db.add(
        ProfileInsight(
            owner_id=uid, category="STYLE", text="说话直接", status="CONFIRMED"
        )
    )
    db.add(
        MemoryItem(
            owner_id=uid,
            memory_type="SEMANTIC",
            content={"text": "x"},
            source_type="USER",
        )
    )
    db.add(MemoryProposal(owner_id=uid, content={"text": "y"}))
    db.add(PaShare(owner_id=uid, display_name="我"))
    request = DemandRequest(
        owner_id=uid,
        status="OPEN",
        visibility_scope="PRIVATE",
        raw_text="找一位前端伙伴",
        goal="找前端伙伴",
    )
    offer = Offer(owner_id=uid, title="辅导", status="ACTIVE")
    db.add(request)
    db.add(offer)
    db.commit()
    request_id, offer_id = request.id, offer.id
    session_id = agent_session(client, headers)
    post = create_post(client, headers)
    other_post = create_post(client, other_headers)
    comment = client.post(
        f"{API}/posts/{other_post['id']}/comments",
        headers=headers,
        json={"client_comment_id": str(uuid.uuid4()), "body": "很好"},
    )
    assert comment.status_code == 201

    assert client.delete(f"{API}/users/me", headers=headers).status_code == 200
    db.expire_all()
    stored = db.get(User, uid)
    assert stored is not None and stored.deactivated_at is not None
    assert db.exec(select(PaShare).where(PaShare.owner_id == uid)).all() == []
    assert db.get(DemandRequest, request_id).status == "CANCELLED"  # type: ignore[union-attr]
    assert db.get(Offer, offer_id).status == "PAUSED"  # type: ignore[union-attr]
    cleared = db.exec(select(Profile).where(Profile.owner_id == uid)).one()
    assert (
        cleared.cards,
        cleared.tags,
        cleared.featured_tags,
        cleared.headline,
        cleared.bio,
    ) == ({}, [], [], None, None)
    assert (
        db.exec(select(ProfileInsight).where(ProfileInsight.owner_id == uid)).all()
        == []
    )
    assert (
        db.exec(select(PublicProfileTag).where(PublicProfileTag.user_id == uid)).all()
        == []
    )
    assert db.exec(select(MemoryItem).where(MemoryItem.owner_id == uid)).all() == []
    assert (
        db.exec(select(MemoryProposal).where(MemoryProposal.owner_id == uid)).all()
        == []
    )
    assert db.get(AgentSession, uuid.UUID(session_id)).status == "ARCHIVED"  # type: ignore[union-attr]
    assert db.get(Post, uuid.UUID(str(post["id"]))).status == "DELETED"  # type: ignore[union-attr]
    assert (
        client.get(f"{API}/posts/{post['id']}", headers=other_headers).status_code
        == 404
    )
    listed = client.get(
        f"{API}/posts/{other_post['id']}/comments", headers=other_headers
    ).json()
    assert comment.json()["id"] not in [item["id"] for item in listed]


@pytest.mark.usefixtures("media_root")
def test_retention_purges_deactivated_accounts(client: TestClient, db: Session) -> None:
    owner_headers, member_headers, _, _, room_id = messaging_fixture(client, db)
    member_id = me_id(client, member_headers)
    said = client.post(
        f"{API}/rooms/{room_id}/messages",
        headers=member_headers,
        json={"client_message_id": str(uuid.uuid4()), "content": "我先走了"},
    )
    assert said.status_code == 201
    session_id = agent_session(client, member_headers)
    assert start_run(client, member_headers, session_id).status_code == 202
    uploaded = reserve_and_put(
        client, member_headers, encoded((32, 32), "PNG"), "image/png"
    )
    assert uploaded.status_code == 204
    media_id = uuid.UUID(uploaded.headers["x-media-id"])
    assert media_file_path(media_id).exists()
    db.add(
        MemoryItem(
            owner_id=member_id,
            memory_type="SEMANTIC",
            content={"t": 1},
            source_type="USER",
        )
    )
    db.commit()
    assert client.delete(f"{API}/users/me", headers=member_headers).status_code == 200

    # Not yet 15 days: nothing is purged.
    run_retention(db)
    assert db.exec(select(AgentSession).where(AgentSession.owner_id == member_id)).all()

    member = db.get(User, member_id)
    assert member is not None
    member.deactivated_at = utc_now() - timedelta(days=16)
    db.add(member)
    db.commit()
    summary = run_retention(db)
    assert summary["accounts"] >= 1
    db.expire_all()
    assert (
        db.exec(select(AgentSession).where(AgentSession.owner_id == member_id)).all()
        == []
    )
    assert db.exec(select(AgentRun).where(AgentRun.user_id == member_id)).all() == []
    assert (
        db.exec(
            select(AgentMessage).where(AgentMessage.session_id == uuid.UUID(session_id))
        ).all()
        == []
    )
    assert (
        db.exec(select(MemoryItem).where(MemoryItem.owner_id == member_id)).all() == []
    )
    assert db.get(MediaObject, media_id) is None
    assert not media_file_path(media_id).exists()
    # What they said in the group stays readable for the others.
    kept = db.get(CommunityMessage, uuid.UUID(said.json()["id"]))
    assert kept is not None and kept.content == "我先走了"
    history = client.get(
        f"{API}/rooms/{room_id}/messages", headers=owner_headers
    ).json()["items"]
    assert any(item["content"] == "我先走了" for item in history)


@pytest.mark.usefixtures("media_root")
def test_retention_purges_old_deleted_content(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    post = create_post(client, headers, body="要删掉的帖子")
    uploaded = reserve_and_put(client, headers, encoded((32, 32), "PNG"), "image/png")
    media_id = uploaded.headers["x-media-id"]
    bound = client.post(
        f"{API}/posts/{post['id']}/media",
        headers={**headers, "If-Match": f'"{post["version"]}"'},
        json={"media_ids": [media_id]},
    )
    assert bound.status_code == 200, bound.text
    version = client.get(f"{API}/posts/{post['id']}", headers=headers).json()["version"]
    assert (
        client.delete(
            f"{API}/posts/{post['id']}", headers={**headers, "If-Match": f'"{version}"'}
        ).status_code
        == 204
    )
    post_id = uuid.UUID(str(post["id"]))
    stored = db.get(Post, post_id)
    assert stored is not None
    db.refresh(stored)
    assert stored.deleted_at is not None
    run_retention(db)
    db.refresh(stored)
    assert stored.body == "要删掉的帖子"  # deleted only today: kept for now

    stored.deleted_at = utc_now() - timedelta(days=31)
    db.add(stored)
    commenter_post = create_post(client, headers)
    comment = Comment(
        post_id=uuid.UUID(str(commenter_post["id"])),
        author_id=stored.author_id,
        client_comment_id=uuid.uuid4(),
        body="旧评论",
        status="DELETED",
        deleted_at=utc_now() - timedelta(days=31),
    )
    db.add(comment)
    db.commit()
    run_retention(db)
    db.expire_all()
    purged = db.get(Post, post_id)
    assert purged is not None and purged.body == ""
    assert db.exec(select(PostMedia).where(PostMedia.post_id == post_id)).all() == []
    assert db.get(MediaObject, uuid.UUID(media_id)) is None
    assert not media_file_path(uuid.UUID(media_id)).exists()
    assert db.get(Comment, comment.id).body == ""  # type: ignore[union-attr]


# 13. Client IP ------------------------------------------------------------------


def test_one_helper_decides_the_client_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    def request(peer: str, forwarded: str | None = None) -> Request:
        headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
        return Request({"type": "http", "client": (peer, 1234), "headers": headers})

    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", False)
    assert client_ip(request("8.8.8.8", "1.2.3.4")) == "8.8.8.8"
    assert client_ip(request("10.0.0.5")) is None
    assert client_ip(request("127.0.0.1")) is None
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    assert client_ip(request("172.18.0.5", "9.9.9.9, 8.8.4.4")) == "8.8.4.4"
    assert client_ip(request("172.18.0.5", "not-an-ip")) is None
    dockerfile = (REPO / "deploy" / "Dockerfile.cloud").read_text()
    assert '"--forwarded-allow-ips", "*"' in dockerfile


# 14. Recovery and public config ----------------------------------------------


def test_password_recovery_never_fails(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from app.api.routes.login import RECOVERY_MESSAGE

    user, _, _ = user_with_password(client, db)

    def broken(**_: object) -> None:
        raise OSError("smtp is down")

    monkeypatch.setattr("app.api.routes.login.send_email", broken)
    with caplog.at_level(logging.ERROR, logger="app.api.routes.login"):
        failed = client.post(f"{API}/password-recovery/{user.email}")
    assert failed.status_code == 200 and failed.json()["message"] == RECOVERY_MESSAGE
    assert "Password recovery email failed" in caplog.text
    monkeypatch.setattr(settings, "SMTP_HOST", None)
    off = client.post(f"{API}/password-recovery/{user.email}")
    assert off.status_code == 200 and off.json()["message"] == RECOVERY_MESSAGE
    unknown = client.post(f"{API}/password-recovery/{random_email()}")
    assert unknown.status_code == 200 and unknown.json()["message"] == RECOVERY_MESSAGE


def test_public_config(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "WEB_SEARCH_PROVIDER", "fake")
    config = client.get(f"{API}/utils/public-config")
    assert config.status_code == 200
    assert config.json() == {
        "emails_enabled": settings.emails_enabled,
        "email_code_required": settings.email_code_required,
        "web_search_enabled": True,
        "web_search_daily_limit": 5,
        "pa_share_enabled": False,
        "google_client_id": None,
    }


# 15. Docs only in development --------------------------------------------------


def test_docs_only_in_development() -> None:
    for environment in ("production", "staging", None):
        assert set(docs_urls(environment).values()) == {None}
    dev = docs_urls("development")
    assert dev["docs_url"] == "/docs" and dev["openapi_url"] == f"{API}/openapi.json"
    # The SDK generator calls app.openapi() directly, which works either way.
    assert f"{API}/utils/public-config" in app.openapi()["paths"]


# 16. Blocking work off the event loop ------------------------------------------


@pytest.mark.usefixtures("media_root")
def test_async_routes_do_database_work_in_threads(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import agent as agent_routes
    from app.api.routes import media as media_routes

    called: list[str] = []

    def recorder(module: Any) -> None:
        original = module.run_in_threadpool

        async def recording(func: Any, *args: Any, **kwargs: Any) -> Any:
            called.append(func.__name__)
            return await original(func, *args, **kwargs)

        monkeypatch.setattr(module, "run_in_threadpool", recording)

    recorder(agent_routes)
    recorder(media_routes)
    _, headers = authenticated_user(client, db)
    assert start_run(client, headers, agent_session(client, headers)).status_code == 202
    assert (
        reserve_and_put(
            client, headers, encoded((16, 16), "PNG"), "image/png"
        ).status_code
        == 204
    )
    assert {"_start_run", "_claim_upload", "reencode_image", "_store_upload"} <= set(
        called
    )


# 17. PDFs -----------------------------------------------------------------------


def objstm_openaction_pdf() -> bytes:
    """A PDF whose /OpenAction JavaScript hides in a compressed object stream."""
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R /OpenAction 4 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] >>",
        4: b"<< /Type /Action /S /JavaScript /JS (app.alert\\('objstm'\\);) >>",
    }
    header, body = b"", b""
    for number, data in objects.items():
        header += b"%d %d " % (number, len(body))
        body += data + b" "
    stream = zlib.compress(header + body)
    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offset5 = len(out)
    out += (
        b"5 0 obj\n<< /Type /ObjStm /N 4 /First %d /Filter /FlateDecode /Length %d >>\nstream\n"
        % (len(header), len(stream))
    )
    out += stream + b"\nendstream\nendobj\n"
    offset6 = len(out)
    rows = [struct.pack(">BHH", 0, 0, 0xFFFF)]
    rows += [struct.pack(">BHH", 2, 5, index) for index in range(4)]
    rows += [struct.pack(">BHH", 1, offset5, 0), struct.pack(">BHH", 1, offset6, 0)]
    xref = b"".join(rows)
    out += (
        b"6 0 obj\n<< /Type /XRef /Size 7 /W [1 2 2] /Root 1 0 R /Length %d >>\nstream\n"
        % len(xref)
    )
    out += xref + b"\nendstream\nendobj\nstartxref\n%d\n%%%%EOF\n" % offset6
    return bytes(out)


@pytest.mark.usefixtures("media_root")
def test_pdf_scripts_in_compressed_streams_are_refused(
    client: TestClient, db: Session
) -> None:
    _, headers = authenticated_user(client, db)
    hidden = objstm_openaction_pdf()
    assert b"/OpenAction" not in hidden and b"/JavaScript" not in hidden
    refused = reserve_and_put(
        client,
        headers,
        hidden,
        "application/pdf",
        purpose="MESSAGE_ATTACHMENT",
        filename="a.pdf",
    )
    assert refused.status_code == 415 and code(refused) == "MEDIA_INVALID_FILE"
    clean = (
        b"%PDF-1.4\n1 0 obj\n<< /Length 30 /Filter /FlateDecode >>\nstream\n"
        + zlib.compress(b"BT /F1 12 Tf (hello) Tj ET")
        + b"\nendstream\nendobj\n%%EOF\n"
    )
    accepted = reserve_and_put(
        client,
        headers,
        clean,
        "application/pdf",
        purpose="MESSAGE_ATTACHMENT",
        filename="b.pdf",
    )
    assert accepted.status_code == 204, accepted.text


# 18. Deployment files --------------------------------------------------------------


def test_deployment_files() -> None:
    compose = (REPO / "deploy" / "compose.tiros-hk.yml").read_text()
    assert "/api/v1/utils/health-check/" in compose and "healthcheck:" in compose
    assert '"--maxmemory", "128mb"' in compose and "mem_limit: 160m" in compose
    ignored = (REPO / ".dockerignore").read_text().split()
    assert {"backend/tests", "**/*.db", "**/.env*"} <= set(ignored)


# 20. Agent name and look ------------------------------------------------------------


def test_agent_name_and_look(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    url = f"{API}/agent/preferences/me"
    default_look = {
        "shape": "spark",
        "color": "cobalt",
        "material": "fabric",
        "hat": "none",
    }
    initial = client.get(url, headers=headers).json()
    assert initial["agent_name"] is None and initial["agent_look"] == default_look
    first = {**headers, "If-Match": '"0"'}
    for bad in (
        {"agent_look": {**default_look, "shape": "dragon"}},
        {"agent_look": {**default_look, "color": "black"}},
        {"agent_look": {**default_look, "extra": "x"}},
        {"agent_name": "名" * 21},
        {"agent_name": "bad\x00name"},
    ):
        assert client.put(url, headers=first, json=bad).status_code == 422, bad
    look = {"shape": "cat", "color": "mint", "material": "jelly", "hat": "santa"}
    saved = client.put(
        url, headers=first, json={"agent_name": " 小蓝 ", "agent_look": look}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["agent_name"] == "小蓝" and saved.json()["agent_look"] == look
    assert saved.json()["version"] == 1
    style = client.put(
        url,
        headers={**headers, "If-Match": '"1"'},
        json={"communication_style": "简洁"},
    )
    assert style.json()["agent_name"] == "小蓝" and style.json()["agent_look"] == look
    reset = client.put(
        url,
        headers={**headers, "If-Match": '"2"'},
        json={"agent_name": None, "agent_look": None},
    )
    assert (
        reset.json()["agent_name"] is None
        and reset.json()["agent_look"] == default_look
    )
    assert reset.json()["communication_style"] == "简洁"
    assert client.put(url, headers=first, json={"agent_name": "x"}).status_code == 412


# 21. Access log -------------------------------------------------------------------


def test_access_log_records_account_events(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
) -> None:
    ip = "11.22.33.23"
    remote = from_ip(ip)
    email, password = random_email(), random_lower_string()
    assert (
        remote.post(
            f"{API}/users/signup", json=signup_payload(email, password)
        ).status_code
        == 200
    )
    login = f"{API}/login/access-token"
    assert (
        remote.post(
            login, data={"username": email, "password": "wrong-pass"}
        ).status_code
        == 400
    )
    assert (
        remote.post(
            login, data={"username": random_email(), "password": "x"}
        ).status_code
        == 400
    )
    token = remote.post(login, data={"username": email, "password": password}).json()[
        "access_token"
    ]
    headers = {"Authorization": f"Bearer {token}"}
    assert (
        remote.post(f"{API}/users/me/sessions:revoke", headers=headers).status_code
        == 204
    )
    user = crud.get_user_by_email(session=db, email=email)
    assert user is not None
    db.refresh(user)
    reset_token = generate_password_reset_token(email=email, version=user.token_version)
    assert (
        remote.post(
            f"{API}/reset-password/",
            json={"token": reset_token, "new_password": "reset-pass-1"},
        ).status_code
        == 200
    )
    token = remote.post(
        login, data={"username": email, "password": "reset-pass-1"}
    ).json()["access_token"]
    assert (
        remote.delete(
            f"{API}/users/me", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 200
    )

    rows = db.exec(
        select(UserAccessLog)
        .where(UserAccessLog.ip == ip)
        .order_by(col(UserAccessLog.created_at))
    ).all()
    mine = [row.event for row in rows if row.user_id == user.id]
    assert mine == [
        "REGISTER",
        "LOGIN_FAILED",
        "LOGIN",
        "LOGOUT_ALL",
        "PASSWORD_RESET",
        "LOGIN",
        "DEACTIVATE",
    ]
    unknown = [row for row in rows if row.user_id is None]
    assert [row.event for row in unknown] == ["LOGIN_FAILED"]
    assert all(row.user_agent == "testclient" for row in rows)

    listed = client.get(
        f"{API}/ops/access-log",
        headers=superuser_token_headers,
        params={"user_id": str(user.id), "limit": 3},
    )
    assert listed.status_code == 200
    assert [item["event"] for item in listed.json()] == [
        "DEACTIVATE",
        "LOGIN",
        "PASSWORD_RESET",
    ]
    assert (
        client.get(
            f"{API}/ops/access-log", headers=normal_user_token_headers
        ).status_code
        == 403
    )

    old = UserAccessLog(
        event="LOGIN", ip=ip, created_at=utc_now() - timedelta(days=201)
    )
    db.add(old)
    db.commit()
    old_id, recent_id = old.id, rows[0].id
    assert prune_access_log(db) >= 1
    db.expire_all()
    assert db.get(UserAccessLog, old_id) is None
    assert db.get(UserAccessLog, recent_id) is not None


# 22. AI-content declaration --------------------------------------------------------


def test_posts_can_be_declared_ai_generated(client: TestClient, db: Session) -> None:
    _, headers = authenticated_user(client, db)
    declared = create_post(client, headers, ai_declared=True)
    assert declared["ai_declared"] is True
    assert create_post(client, headers)["ai_declared"] is False
    fetched = client.get(f"{API}/posts/{declared['id']}", headers=headers).json()
    assert fetched["ai_declared"] is True


# 23. Sensitive memories ---------------------------------------------------------------


def tool_context(client: TestClient, db: Session) -> ToolContext:
    user, headers = authenticated_user(client, db)
    session_id = uuid.UUID(agent_session(client, headers))
    run = AgentRun(session_id=session_id, user_id=user.id, status="COMPLETED")
    db.add(run)
    db.commit()
    return ToolContext(
        session=db, user_id=user.id, agent_session_id=session_id, run_id=run.id
    )


def test_memory_with_an_id_number_is_not_proposed(
    client: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    context = tool_context(client, db)
    text = "我的身份证号是 11010519491231002X，帮我记住"
    with caplog.at_level(logging.INFO, logger="app.agent.tools"):
        result = ProposeMemoryChangesTool().execute(
            context,
            ProposeMemoryChangesArgs(memory_type="SEMANTIC", content={"text": text}),
        )
    assert not result.ok and result.code == "SENSITIVE_INFO_DROPPED"
    assert (
        db.exec(
            select(MemoryProposal).where(MemoryProposal.run_id == context.run_id)
        ).all()
        == []
    )
    assert "id_number" in caplog.text and "11010519491231002X" not in caplog.text
    fine = ProposeMemoryChangesTool().execute(
        context,
        ProposeMemoryChangesArgs(memory_type="SEMANTIC", content={"text": "喜欢攀岩"}),
    )
    assert fine.ok


def test_profile_patch_with_a_health_statement_is_not_proposed(
    client: TestClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    context = tool_context(client, db)
    with caplog.at_level(logging.INFO, logger="app.agent.tools"):
        result = ProposeProfilePatchTool().execute(
            context, ProfilePatchArgs(bio="我患有抑郁症，最近在住院治疗")
        )
    assert not result.ok and result.code == "SENSITIVE_INFO_DROPPED"
    assert (
        db.exec(
            select(MemoryProposal).where(MemoryProposal.run_id == context.run_id)
        ).all()
        == []
    )
    assert "抑郁症" not in caplog.text
