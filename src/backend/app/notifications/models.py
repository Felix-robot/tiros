import uuid
from datetime import datetime

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from app.agent.models import utc_now


class UserNotification(SQLModel, table=True):
    __tablename__ = "user_notification"
    __table_args__ = (UniqueConstraint("event_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    event_id: uuid.UUID = Field(foreign_key="outbox_event.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    event_type: str = Field(max_length=64)
    resource_id: uuid.UUID = Field(index=True)
    created_at: datetime = Field(default_factory=utc_now)
    read_at: datetime | None = None


class NotificationPreference(SQLModel, table=True):
    __tablename__ = "notification_preference"
    __table_args__ = (UniqueConstraint("user_id", "event_type"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    event_type: str = Field(max_length=64)
    enabled: bool = True
    updated_at: datetime = Field(default_factory=utc_now)
