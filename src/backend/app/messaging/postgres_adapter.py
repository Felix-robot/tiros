import uuid

from sqlmodel import Session

from app.messaging.models import CommunityMessage, CommunityRoom
from app.messaging.schemas import MessageCreate, RoomCreate
from app.messaging.service import create_room, send_message


class PostgresCommunityMessagingAdapter:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create_room(
        self, *, community_id: uuid.UUID, actor_id: uuid.UUID, data: RoomCreate
    ) -> CommunityRoom:
        return create_room(
            self.session, community_id=community_id, actor_id=actor_id, data=data
        )

    def send_message(
        self, *, room_id: uuid.UUID, actor_id: uuid.UUID, data: MessageCreate
    ) -> tuple[CommunityMessage, bool]:
        return send_message(self.session, room_id=room_id, actor_id=actor_id, data=data)
