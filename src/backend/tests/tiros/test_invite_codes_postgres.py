"""验收 5: two people racing for the 10th place — only one gets in."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlmodel import Session, select

from app import crud
from app.community.invite_codes import (
    ClientFingerprint,
    current_invite_code,
    join_with_code,
)
from app.community.models import CommunityInvite
from app.community.schemas import CommunityCreate
from app.community.service import CommunityError, create_community
from app.core.db import engine
from app.models import User, UserCreate

pytestmark = pytest.mark.skipif(
    engine.url.get_backend_name() != "postgresql",
    reason="row-lock concurrency requires PostgreSQL",
)


def _user(db: Session) -> User:
    return crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"code-race-{uuid.uuid4().hex}@example.com",
            password="code-race-password",
        ),
    )


def test_last_place_is_taken_by_exactly_one(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "INVITE_CODE_MAX_USES", 10)
    owner = _user(db)
    community = create_community(
        db,
        owner_id=owner.id,
        data=CommunityCreate(name="Race", slug=f"race-{uuid.uuid4().hex[:12]}"),
    )
    code = current_invite_code(db, community_id=community.id, viewer_id=owner.id)
    raw_code = code.invite.code
    assert raw_code
    for _ in range(9):
        join_with_code(
            db,
            raw_code=raw_code,
            user=_user(db),
            idempotency_key=uuid.uuid4().hex,
            client=ClientFingerprint(),
        )
    racers = [_user(db).id for _ in range(4)]
    barrier = Barrier(len(racers))

    def attempt(user_id: uuid.UUID) -> str:
        with Session(engine) as session:
            user = session.get(User, user_id)
            assert user is not None
            barrier.wait()
            try:
                join_with_code(
                    session,
                    raw_code=raw_code,
                    user=user,
                    idempotency_key=f"race-{user_id}",
                    client=ClientFingerprint(),
                )
            except CommunityError as error:
                return error.code
            return "JOINED"

    with ThreadPoolExecutor(max_workers=len(racers)) as executor:
        outcomes = sorted(executor.map(attempt, racers))
    assert outcomes == ["INVITE_UNAVAILABLE"] * 3 + ["JOINED"]
    db.expire_all()
    invites = db.exec(
        select(CommunityInvite).where(CommunityInvite.community_id == community.id)
    ).all()
    statuses = sorted(invite.status for invite in invites)
    assert statuses == ["ACTIVE", "EXHAUSTED"]
    exhausted = next(invite for invite in invites if invite.status == "EXHAUSTED")
    assert exhausted.used_count == 10


def test_concurrent_first_reads_create_one_code(db: Session) -> None:
    owner = _user(db)
    members = [_user(db) for _ in range(3)]
    community = create_community(
        db,
        owner_id=owner.id,
        data=CommunityCreate(name="Race2", slug=f"race2-{uuid.uuid4().hex[:12]}"),
    )
    code = current_invite_code(db, community_id=community.id, viewer_id=owner.id)
    assert code.invite.code
    for member in members:
        join_with_code(
            db,
            raw_code=code.invite.code,
            user=member,
            idempotency_key=uuid.uuid4().hex,
            client=ClientFingerprint(),
        )
    # Retire the code behind the service's back, then read concurrently.
    invite = db.get(CommunityInvite, code.invite.id)
    assert invite is not None
    invite.status = "REVOKED"
    db.add(invite)
    db.commit()
    barrier = Barrier(len(members))

    def read(user_id: uuid.UUID) -> str:
        with Session(engine) as session:
            barrier.wait()
            view = current_invite_code(
                session, community_id=community.id, viewer_id=user_id
            )
            return str(view.invite.code)

    with ThreadPoolExecutor(max_workers=len(members)) as executor:
        codes = set(executor.map(read, [member.id for member in members]))
    assert len(codes) == 1


def test_last_search_slot_is_taken_by_exactly_one(
    db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.config import settings
    from app.research.providers import FakeSearchProvider
    from app.research.service import run_web_research

    monkeypatch.setattr(settings, "WEB_SEARCH_DAILY_LIMIT", 1)
    user_id = _user(db).id
    barrier = Barrier(4)

    def attempt(_: int) -> str:
        with Session(engine) as session:
            barrier.wait()
            outcome = run_web_research(
                session,
                user_id=user_id,
                run_id=None,
                question="创业补贴",
                sub_questions=[],
                provider=FakeSearchProvider(),
                fetcher=None,
            )
            session.commit()
            return outcome.status

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(attempt, range(4)))
    assert statuses.count("quota_exceeded") == 3
