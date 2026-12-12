import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlmodel import Session, col, select

from app import crud
from app.community.schemas import CommunityCreate
from app.community.service import create_community
from app.core.db import engine
from app.messaging.models import CommunityMessage
from app.messaging.schemas import MessageCreate, RoomCreate
from app.messaging.service import create_room, send_message
from app.models import UserCreate


@pytest.mark.skipif(
    engine.url.get_backend_name() != "postgresql",
    reason="row-lock concurrency requires PostgreSQL",
)
def test_postgres_room_sequence_is_atomic(db: Session) -> None:
    owner = crud.create_user(
        session=db,
        user_create=UserCreate(
            email=f"message-owner-{uuid.uuid4().hex}@example.com",
            password="message-postgres-password",
        ),
    )
    community = create_community(
        db,
        owner_id=owner.id,
        data=CommunityCreate(
            name="Atomic messaging", slug=f"message-{uuid.uuid4().hex[:12]}"
        ),
    )
    room = create_room(
        db,
        community_id=community.id,
        actor_id=owner.id,
        data=RoomCreate(name="general"),
    )
    message_ids = [uuid.uuid4() for _ in range(8)]

    def send(client_message_id: uuid.UUID) -> int:
        with Session(engine) as session:
            message, created = send_message(
                session,
                room_id=room.id,
                actor_id=owner.id,
                data=MessageCreate(
                    client_message_id=client_message_id,
                    content=f"message-{client_message_id}",
                ),
            )
            assert created is True
            return message.seq

    with ThreadPoolExecutor(max_workers=8) as executor:
        sequences = list(executor.map(send, message_ids))
    assert sorted(sequences) == list(range(1, 9))
    persisted = db.exec(
        select(CommunityMessage)
        .where(CommunityMessage.room_id == room.id)
        .order_by(col(CommunityMessage.seq))
    ).all()
    assert [message.seq for message in persisted] == list(range(1, 9))
