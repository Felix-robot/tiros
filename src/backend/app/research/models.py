import uuid
from datetime import datetime

from sqlalchemy import Index
from sqlmodel import Field, SQLModel

from app.agent.models import utc_now


class WebSearchUsage(SQLModel, table=True):
    """One row per charged web search (每次联网检索算 1 次).

    ``usage_day`` is the calendar day in WEB_SEARCH_TIMEZONE so the quota
    resets at local midnight, not UTC midnight.
    """

    __tablename__ = "web_search_usage"
    __table_args__ = (Index("ix_web_search_usage_user_day", "user_id", "usage_day"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id")
    usage_day: str = Field(max_length=10)
    run_id: uuid.UUID | None = Field(default=None)
    status: str = Field(max_length=32)
    query_count: int = Field(default=1, ge=0)
    source_count: int = Field(default=0, ge=0)
    created_at: datetime = Field(default_factory=utc_now)
