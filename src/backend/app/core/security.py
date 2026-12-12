import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from pwdlib.hashers.bcrypt import BcryptHasher

from app.core.config import settings

# OWASP's minimum Argon2id profile (19 MiB, 2 passes, 1 lane). Hashes made with
# the old pwdlib defaults (64 MiB, t=3, p=4) still verify, and
# ``verify_and_update`` returns a new hash for them, which login stores.
password_hash = PasswordHash(
    (
        Argon2Hasher(
            memory_cost=settings.PASSWORD_HASH_MEMORY_COST_KIB,
            time_cost=settings.PASSWORD_HASH_TIME_COST,
            parallelism=settings.PASSWORD_HASH_PARALLELISM,
        ),
        BcryptHasher(),
    )
)


ALGORITHM = "HS256"


class ServerBusyError(Exception):
    """A bounded resource (password hashing, image decoding) stayed busy too
    long. Rendered as 503 problem+json "服务器繁忙，请稍后再试"."""


# Every hash or verification holds one slot, so at most
# PASSWORD_HASH_CONCURRENCY Argon2 buffers exist at once, however many login
# or sign-up requests arrive together.
_hash_slots = threading.BoundedSemaphore(settings.PASSWORD_HASH_CONCURRENCY)
# The hashing itself runs on that many dedicated threads. glibc gives every
# thread its own malloc arena and keeps freed Argon2 buffers there, so hashing
# on the request threads (up to 40) would leave one buffer behind per thread
# that ever hashed, slots or not.
_hash_threads = ThreadPoolExecutor(
    max_workers=settings.PASSWORD_HASH_CONCURRENCY, thread_name_prefix="password-hash"
)


@contextmanager
def _hash_slot() -> Iterator[None]:
    if not _hash_slots.acquire(timeout=settings.PASSWORD_HASH_WAIT_SECONDS):
        raise ServerBusyError("password hashing is saturated")
    try:
        yield
    finally:
        _hash_slots.release()


def create_access_token(
    subject: str | Any, expires_delta: timedelta, *, version: int = 0
) -> str:
    """``ver`` is the account's token version; bumping it (password change,
    password reset, email change, sign out everywhere) revokes older tokens."""
    expire = datetime.now(UTC) + expires_delta
    to_encode = {"exp": expire, "sub": str(subject), "ver": version}
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def _hashing[T](func: Callable[..., T], *args: Any) -> T:
    with _hash_slot():
        return _hash_threads.submit(func, *args).result()


def verify_password(
    plain_password: str, hashed_password: str
) -> tuple[bool, str | None]:
    return _hashing(password_hash.verify_and_update, plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return _hashing(password_hash.hash, password)
