import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session

from app import crud
from app.community.schemas import CommunityCreate, CommunityInviteCreate
from app.community.service import (
    CommunityError,
    create_community,
    create_invite,
    redeem_invite,
)
from app.core.config import settings
from app.core.db import engine
from app.models import User, UserCreate


@pytest.mark.skipif(
    engine.url.get_backend_name() != "postgresql",
    reason="row-lock concurrency requires PostgreSQL",
)
def test_postgres_invite_max_uses_is_atomic(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Legacy long-token links are off by default (Tiros uses 6-char codes);
    # the atomic guarantee still matters if an operator re-enables them.
    monkeypatch.setattr(settings, "LEGACY_INVITE_TOKENS_ENABLED", True)
    owner = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"owner-{uuid.uuid4().hex}@example.com",
            password="community-postgres-password",
        ),
    )
    users = [
        crud.create_user(
            session=db,
            user_create=UserCreate(
                email=f"member-{uuid.uuid4().hex}@example.com",
                password="community-postgres-password",
            ),
        )
        for _ in range(2)
    ]
    community = create_community(
        db,
        owner_id=owner.id,
        data=CommunityCreate(
            name="Atomic invite test", slug=f"atomic-{uuid.uuid4().hex[:12]}"
        ),
    )
    _, token = create_invite(
        db,
        community_id=community.id,
        actor_id=owner.id,
        data=CommunityInviteCreate(
            max_uses=1,
            expires_at=datetime.now(UTC) + timedelta(minutes=10),
        ),
    )

    def attempt(user_id: uuid.UUID) -> str:
        with Session(engine) as session:
            user = session.get(User, user_id)
            assert user is not None
            try:
                redeem_invite(
                    session,
                    raw_token=token,
                    user=user,
                    idempotency_key=f"atomic-{user_id}",
                )
            except CommunityError as error:
                return error.code
            return "JOINED"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(attempt, [user.id for user in users]))
    assert sorted(outcomes) == ["INVITE_NOT_FOUND", "JOINED"]
