from collections.abc import Generator

import pytest
from sqlmodel import Session, delete

from app.community.models import InviteCodeAttempt


@pytest.fixture(autouse=True)
def clean_invite_attempts(db: Session) -> Generator[None]:
    """TestClient always reports the same IP; keep throttling per test."""

    db.exec(delete(InviteCodeAttempt))  # type: ignore[call-overload]
    db.commit()
    yield
    db.exec(delete(InviteCodeAttempt))  # type: ignore[call-overload]
    db.commit()
