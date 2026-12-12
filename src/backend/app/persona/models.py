import uuid
from datetime import datetime

from sqlalchemy import JSON, Column, Index
from sqlmodel import Field, SQLModel

from app.agent.models import utc_now


class ProfileInsight(SQLModel, table=True):
    """One line of "Tiros 眼中的 ta".

    status: PENDING (only the owner sees it) -> CONFIRMED. Deleting stores the
    text in ProfileInsightExclusion and hard-deletes this row, so it can never
    be shown again. ``evidence`` is internal (AgentMessage ids) and is never
    returned by any API.
    """

    __tablename__ = "profile_insight"
    __table_args__ = (Index("ix_profile_insight_owner_status", "owner_id", "status"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    category: str = Field(max_length=32)  # STYLE | INTEREST
    text: str = Field(max_length=64)
    status: str = Field(default="PENDING", max_length=16)
    visibility: str = Field(default="PRIVATE", max_length=16)
    evidence: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False, default=list)
    )
    generation_id: uuid.UUID | None = Field(default=None)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    confirmed_at: datetime | None = None
    version: int = Field(default=1, ge=1)


class ProfileInsightExclusion(SQLModel, table=True):
    """Insights the user deleted; passed to the model so they are not redone."""

    __tablename__ = "profile_insight_exclusion"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    category: str = Field(max_length=32)
    text: str = Field(max_length=64)
    created_at: datetime = Field(default_factory=utc_now)


class ProfileInsightState(SQLModel, table=True):
    __tablename__ = "profile_insight_state"

    owner_id: uuid.UUID = Field(foreign_key="user.id", primary_key=True)
    last_generated_at: datetime | None = None
    messages_at_last_generation: int = Field(default=0, ge=0)
    generation_count: int = Field(default=0, ge=0)
    # The pending reminder is mentioned once per generation in chat.
    reminder_generation_id: uuid.UUID | None = None
    reminder_mentioned_at: datetime | None = None
    last_error: str | None = Field(default=None, max_length=255)
    updated_at: datetime = Field(default_factory=utc_now)
