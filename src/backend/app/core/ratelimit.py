"""Request throttling shared by the routes (安全审查 2026-12-11 第 4、3 条).

* ``client_ip`` is the one place that decides who the caller is.
* ``rate_limit`` / ``ensure_below`` / ``record`` count actions in fixed
  windows: Redis ``INCR`` + ``EXPIRE`` in production, an in-process table when
  Redis is unavailable or TASK_QUEUE_MODE=inline (local and tests).
* ``StreamSlots`` caps the event streams one user may hold open at once.

Over the limit the caller gets 429 problem+json, code ``RATE_LIMITED``,
detail "操作太频繁，请稍后再试", with ``Retry-After``.
"""

import hashlib
import ipaddress
import logging
import math
import threading
import time
from typing import Protocol

from fastapi import HTTPException, Request
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import settings

logger = logging.getLogger(__name__)

RATE_LIMITED_MESSAGE = "操作太频繁，请稍后再试"


# --------------------------------------------------------------------------
# Who is calling
# --------------------------------------------------------------------------


def client_ip(request: Request) -> str | None:
    """The caller's public IP address, or None when it cannot be known.

    In production uvicorn runs with ``--forwarded-allow-ips '*'`` behind Caddy,
    which overwrites X-Forwarded-For, so ``request.client`` already is the real
    address. With TRUST_PROXY_HEADERS the right-most X-Forwarded-For entry
    (appended by our proxy, never supplied by the client) wins. Private and
    loopback peers are ignored: counting the proxy's own address would make
    one shared bucket for every user.
    """

    ip = request.client.host if request.client else None
    if settings.TRUST_PROXY_HEADERS:
        hops = [
            item.strip()
            for item in request.headers.get("x-forwarded-for", "").split(",")
            if item.strip()
        ]
        if hops:
            ip = hops[-1]
    if ip is None:
        return None
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return None
    if address.is_private or address.is_loopback or address.is_unspecified:
        return None
    return str(address)


def user_agent(request: Request) -> str | None:
    value = request.headers.get("user-agent")
    return value[:255] if value else None


# --------------------------------------------------------------------------
# Counters
# --------------------------------------------------------------------------


def parse_rule(rule: str) -> tuple[int, int]:
    """``"10/600"`` -> (10 actions, 600-second window)."""
    count, _, seconds = rule.partition("/")
    return int(count), int(seconds)


class _Counter(Protocol):
    def incr(self, key: str, window: int, amount: int = 1) -> tuple[int, int]: ...
    def peek(self, key: str) -> tuple[int, int]: ...


class MemoryCounter:
    """Fixed-window counters in this process (one api process in production)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[str, tuple[float, int]] = {}
        self._last_prune = time.monotonic()

    def _prune(self, now: float) -> None:
        if now - self._last_prune < 60:
            return
        self._last_prune = now
        for key, (expires, _) in list(self._windows.items()):
            if expires <= now:
                del self._windows[key]

    def incr(self, key: str, window: int, amount: int = 1) -> tuple[int, int]:
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            expires, count = self._windows.get(key, (0.0, 0))
            if expires <= now:
                expires, count = now + window, 0
            count += amount
            self._windows[key] = (expires, count)
            return count, max(1, math.ceil(expires - now))

    def peek(self, key: str) -> tuple[int, int]:
        now = time.monotonic()
        with self._lock:
            expires, count = self._windows.get(key, (0.0, 0))
            if expires <= now:
                return 0, 0
            return count, max(1, math.ceil(expires - now))

    def clear(self) -> None:
        with self._lock:
            self._windows.clear()


class RedisCounter:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis

    def incr(self, key: str, window: int, amount: int = 1) -> tuple[int, int]:
        count = int(self.redis.incrby(key, amount))
        ttl = int(self.redis.ttl(key))
        if count == amount or ttl < 0:
            # New window, or a key that lost its expiry (crash between calls).
            self.redis.expire(key, window)
            ttl = window
        return count, max(1, ttl)

    def peek(self, key: str) -> tuple[int, int]:
        value = self.redis.get(key)
        if value is None:
            return 0, 0
        return int(value), max(1, int(self.redis.ttl(key)))


_memory = MemoryCounter()
_redis_client: Redis | None = None
_redis_down_until = 0.0
_redis_lock = threading.Lock()


def _redis() -> Redis | None:
    """Redis in production; None (in-memory) in inline mode or while Redis
    has recently failed, so an outage costs one short timeout per 30 s."""

    global _redis_client
    if settings.TASK_QUEUE_MODE != "arq" or time.monotonic() < _redis_down_until:
        return None
    with _redis_lock:
        if _redis_client is None:
            _redis_client = Redis.from_url(
                settings.REDIS_URL, socket_timeout=0.5, socket_connect_timeout=0.5
            )
        return _redis_client


def _redis_failed(exc: Exception) -> None:
    global _redis_down_until
    _redis_down_until = time.monotonic() + 30
    logger.warning("Rate limiter falls back to memory: Redis unavailable (%s)", exc)


def _incr(key: str, window: int, amount: int = 1) -> tuple[int, int]:
    redis = _redis()
    if redis is not None:
        try:
            return RedisCounter(redis).incr(key, window, amount)
        except RedisError as exc:
            _redis_failed(exc)
    return _memory.incr(key, window, amount)


def _peek(key: str) -> tuple[int, int]:
    redis = _redis()
    if redis is not None:
        try:
            return RedisCounter(redis).peek(key)
        except RedisError as exc:
            _redis_failed(exc)
    return _memory.peek(key)


def _key(scope: str, identity: str) -> str:
    digest = hashlib.sha256(f"{scope}:{identity}".encode()).hexdigest()[:32]
    return f"rl:{scope}:{digest}"


def rate_limited(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={"code": "RATE_LIMITED", "message": RATE_LIMITED_MESSAGE},
        headers={"Retry-After": str(max(1, retry_after))},
    )


def rate_limit(scope: str, identity: object | None, rule: str) -> None:
    """Count one action for ``identity`` and raise 429 once over the rule."""

    if not settings.RATE_LIMIT_ENABLED or identity is None:
        return
    limit, window = parse_rule(rule)
    count, ttl = _incr(_key(scope, str(identity)), window)
    if count > limit:
        raise rate_limited(ttl)


def ensure_below(scope: str, identity: object | None, rule: str) -> None:
    """Raise 429 if ``identity`` already used up the rule; count nothing.

    Pair with ``record`` to count only failures (wrong passwords)."""

    if not settings.RATE_LIMIT_ENABLED or identity is None:
        return
    limit, _ = parse_rule(rule)
    count, ttl = _peek(_key(scope, str(identity)))
    if count >= limit:
        raise rate_limited(ttl)


def record(scope: str, identity: object | None, rule: str) -> None:
    if not settings.RATE_LIMIT_ENABLED or identity is None:
        return
    _, window = parse_rule(rule)
    _incr(_key(scope, str(identity)), window)


def reset_memory_counters() -> None:
    """Tests: forget every in-process window."""
    _memory.clear()
    _streams.clear()


# --------------------------------------------------------------------------
# Concurrent event streams per user
# --------------------------------------------------------------------------

STREAM_SLOT_TTL_SECONDS = 120


class StreamSlots:
    """Counts the open event streams per user. Redis counter whose TTL every
    open stream refreshes (a crashed process cannot leak slots for longer than
    the TTL); an in-process table otherwise. ``acquire`` returns which store
    took the slot so ``release`` gives it back to the same one."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._open: dict[str, int] = {}

    def clear(self) -> None:
        with self._lock:
            self._open.clear()

    @staticmethod
    def _key(user_id: object) -> str:
        return f"sse:open:{user_id}"

    def acquire(self, user_id: object) -> str | None:
        cap = settings.SSE_MAX_STREAMS_PER_USER
        key = self._key(user_id)
        redis = _redis()
        if redis is not None:
            try:
                count = int(redis.incr(key))
                redis.expire(key, STREAM_SLOT_TTL_SECONDS)
                if count > cap:
                    redis.decr(key)
                    return None
                return "redis"
            except RedisError as exc:
                _redis_failed(exc)
        with self._lock:
            if self._open.get(key, 0) >= cap:
                return None
            self._open[key] = self._open.get(key, 0) + 1
            return "memory"

    def refresh(self, user_id: object, store: str) -> None:
        if store != "redis" or (redis := _redis()) is None:
            return
        try:
            redis.expire(self._key(user_id), STREAM_SLOT_TTL_SECONDS)
        except RedisError as exc:
            _redis_failed(exc)

    def release(self, user_id: object, store: str) -> None:
        key = self._key(user_id)
        if store == "redis":
            redis = _redis_client
            if redis is None:
                return
            try:
                if int(redis.decr(key)) <= 0:
                    redis.delete(key)
            except RedisError as exc:
                _redis_failed(exc)
            return
        with self._lock:
            remaining = self._open.get(key, 0) - 1
            if remaining > 0:
                self._open[key] = remaining
            else:
                self._open.pop(key, None)

    def open_count(self, user_id: object) -> int:
        with self._lock:
            return self._open.get(self._key(user_id), 0)


def too_many_streams() -> HTTPException:
    return HTTPException(
        status_code=429,
        detail={
            "code": "TOO_MANY_STREAMS",
            "message": "同时打开的实时连接太多，请关闭其他页面后再试",
        },
        headers={"Retry-After": "5"},
    )


_streams = StreamSlots()


def stream_slots() -> StreamSlots:
    return _streams
