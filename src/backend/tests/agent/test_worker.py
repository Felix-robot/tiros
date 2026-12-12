import asyncio
import uuid
from typing import Any

import pytest
from sqlmodel import Session

from app.agent.models import OutboxEvent
from app.worker import consume_outbox_event_job, publish_outbox_job


class RecordingRedis:
    def __init__(self) -> None:
        self.jobs: list[tuple[str, tuple[Any, ...]]] = []

    async def enqueue_job(self, function: str, *args: Any) -> None:
        self.jobs.append((function, args))


def test_outbox_publisher_is_at_least_once_and_consumer_is_idempotent(
    db: Session,
) -> None:
    event = OutboxEvent(
        aggregate_type="demand_request",
        aggregate_id=uuid.uuid4(),
        event_type="REQUEST_PUBLISHED",
        payload={"request_id": str(uuid.uuid4()), "version": 2},
    )
    db.add(event)
    db.commit()
    db.refresh(event)
    redis = RecordingRedis()

    asyncio.run(publish_outbox_job({"redis": redis}))
    asyncio.run(publish_outbox_job({"redis": redis}))

    expected_job = ("consume_outbox_event_job", (str(event.id),))
    assert redis.jobs.count(expected_job) == 2

    asyncio.run(consume_outbox_event_job({}, str(event.id)))
    db.expire_all()
    published = db.get(OutboxEvent, event.id)
    assert published is not None
    assert published.status == "PUBLISHED"
    assert published.published_at is not None
    first_published_at = published.published_at

    asyncio.run(consume_outbox_event_job({}, str(event.id)))
    db.expire_all()
    replayed = db.get(OutboxEvent, event.id)
    assert replayed is not None
    assert replayed.status == "PUBLISHED"
    assert replayed.published_at == first_published_at


def test_unsupported_outbox_event_remains_pending_for_retry(db: Session) -> None:
    event = OutboxEvent(
        aggregate_type="test",
        aggregate_id=uuid.uuid4(),
        event_type="UNKNOWN_EVENT",
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    with pytest.raises(ValueError, match="Unsupported outbox event type"):
        asyncio.run(consume_outbox_event_job({}, str(event.id)))

    db.expire_all()
    pending = db.get(OutboxEvent, event.id)
    assert pending is not None
    assert pending.status == "PENDING"
    assert pending.published_at is None


@pytest.mark.parametrize(
    "event_type",
    [
        "REQUEST_CREATED",
        "REQUEST_CHANGED",
        "REQUEST_OPEN",
        "REQUEST_PAUSED",
        "REQUEST_FULFILLED",
        "REQUEST_CANCELLED",
        "OFFER_CREATED",
        "OFFER_CHANGED",
        "OFFER_ACTIVE",
        "OFFER_PAUSED",
        "INVITATION_SENT",
    ],
)
def test_phase2_outbox_events_are_consumed_idempotently(
    db: Session, event_type: str
) -> None:
    event = OutboxEvent(
        aggregate_type="phase2",
        aggregate_id=uuid.uuid4(),
        event_type=event_type,
    )
    db.add(event)
    db.commit()
    db.refresh(event)

    asyncio.run(consume_outbox_event_job({}, str(event.id)))
    asyncio.run(consume_outbox_event_job({}, str(event.id)))

    db.expire_all()
    published = db.get(OutboxEvent, event.id)
    assert published is not None
    assert published.status == "PUBLISHED"
    assert published.published_at is not None
