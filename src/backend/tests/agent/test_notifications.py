import uuid

from sqlmodel import Session, select

from app.agent.models import Connection, OutboxEvent
from app.models import User
from app.notifications.models import NotificationPreference, UserNotification
from app.worker import consume_outbox_event_job


def test_connection_notification_is_idempotent_and_respects_preference(db: Session) -> None:
    import asyncio

    sender = User(email=f"sender-{uuid.uuid4()}@example.com", hashed_password="x")
    recipient = User(email=f"recipient-{uuid.uuid4()}@example.com", hashed_password="x")
    db.add(sender)
    db.add(recipient)
    db.flush()
    connection = Connection(
        requester_id=sender.id, recipient_id=recipient.id,
        request_id=uuid.uuid4(), offer_id=uuid.uuid4(),
        match_run_id=uuid.uuid4(), candidate_id=uuid.uuid4(),
        idempotency_key=str(uuid.uuid4()), initial_message="hi",
    )
    db.add(connection)
    db.flush()
    first = OutboxEvent(aggregate_type="connection", aggregate_id=connection.id, event_type="INVITATION_SENT")
    db.add(first)
    db.commit()
    asyncio.run(consume_outbox_event_job({}, str(first.id)))
    asyncio.run(consume_outbox_event_job({}, str(first.id)))
    notices = db.exec(select(UserNotification).where(UserNotification.event_id == first.id)).all()
    assert len(notices) == 1
    assert notices[0].user_id == recipient.id

    db.add(NotificationPreference(user_id=recipient.id, event_type="INVITATION_SENT", enabled=False))
    second = OutboxEvent(aggregate_type="connection", aggregate_id=connection.id, event_type="INVITATION_SENT")
    db.add(second)
    db.commit()
    asyncio.run(consume_outbox_event_job({}, str(second.id)))
    assert db.exec(select(UserNotification).where(UserNotification.event_id == second.id)).first() is None
