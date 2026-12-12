import os
from collections.abc import Generator

os.environ.setdefault("DATABASE_URL", "sqlite:///./test-agent.db")

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, delete

from app.core.config import settings
from app.core.db import engine, init_db
from app.main import app
from app.models import Item, User
from tests.utils.user import authentication_token_from_email
from tests.utils.utils import get_superuser_token_headers

RELAXED_LIMITS = {
    "RATE_LIMIT_ENABLED": False,
    "AGENT_DAILY_RUNS_PER_USER": 1_000_000,
    "AGENT_DAILY_TOKENS_PER_USER": 10**12,
    "AGENT_DAILY_TOKENS_GLOBAL": 10**12,
    "FREE_GROUP_TIRO_REPLIES_PER_DAY": 1_000_000,
    "FREE_OPEN_NEEDS": 1_000_000,
    "WEB_SEARCH_GLOBAL_DAILY_LIMIT": 1_000_000,
    # Sign-up codes would follow the local .env SMTP settings; the suite signs
    # up many users directly. tests/api/test_email_codes.py turns them on.
    "EMAIL_CODE_SIGNUP": False,
}


@pytest.fixture(scope="session", autouse=True)
def relaxed_limits() -> Generator[None]:
    """Rate limits, daily usage caps and sign-up email codes are off for the suite, which reuses a
    few users all day long; the tests for those limits switch them back on
    (tests/api/test_security_hardening.py)."""

    from app.core.ratelimit import reset_memory_counters

    saved = {name: getattr(settings, name) for name in RELAXED_LIMITS}
    for name, value in RELAXED_LIMITS.items():
        setattr(settings, name, value)
    reset_memory_counters()
    yield
    for name, value in saved.items():
        setattr(settings, name, value)


@pytest.fixture(scope="session", autouse=True)
def db() -> Generator[Session]:
    if engine.url.get_backend_name() == "sqlite":
        SQLModel.metadata.drop_all(engine)
        SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        init_db(session)
        yield session
        if engine.url.get_backend_name() == "sqlite":
            statement = delete(Item)
            session.execute(statement)
            statement = delete(User)
            session.execute(statement)
            session.commit()
    if engine.url.get_backend_name() == "sqlite":
        SQLModel.metadata.drop_all(engine)


@pytest.fixture(scope="module")
def client() -> Generator[TestClient]:
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def superuser_token_headers(client: TestClient) -> dict[str, str]:
    return get_superuser_token_headers(client)


@pytest.fixture(scope="module")
def normal_user_token_headers(client: TestClient, db: Session) -> dict[str, str]:
    return authentication_token_from_email(
        client=client, email=settings.EMAIL_TEST_USER, db=db
    )


@pytest.fixture
def v6_features(monkeypatch: pytest.MonkeyPatch) -> None:
    """Turn on the V6 features that are off by product decision (long invite
    links, join approval, invite policy, contact requests, group files) so the
    code behind those switches stays tested."""

    from app.core.config import settings as app_settings

    for name in (
        "LEGACY_INVITE_TOKENS_ENABLED",
        "COMMUNITY_JOIN_APPROVAL_ENABLED",
        "COMMUNITY_INVITE_POLICY_ENABLED",
        "CONTACT_REQUESTS_ENABLED",
        "COMMUNITY_FILES_ENABLED",
    ):
        monkeypatch.setattr(app_settings, name, True)
