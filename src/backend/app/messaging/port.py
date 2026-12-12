import uuid
from typing import Protocol

from app.messaging.models import CommunityMessage, CommunityRoom
from app.messaging.schemas import MessageCreate, RoomCreate


class CommunityMessagingPort(Protocol):
    """Storage boundary kept stable for a future Matrix adapter."""

    def create_room(
        self, *, community_id: uuid.UUID, actor_id: uuid.UUID, data: RoomCreate
    ) -> CommunityRoom: ...

    def send_message(
        self, *, room_id: uuid.UUID, actor_id: uuid.UUID, data: MessageCreate
    ) -> tuple[CommunityMessage, bool]: ...
