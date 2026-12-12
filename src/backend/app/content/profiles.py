import uuid
from datetime import datetime

from sqlalchemy import Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.agent.models import utc_now


class PublicProfile(SQLModel, table=True):
    __tablename__ = "public_profile"
    __table_args__ = (Index("ix_public_profile_institution_trgm", "institution",
                            postgresql_using="gin", postgresql_ops={"institution": "gin_trgm_ops"}),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", unique=True, index=True)
    handle: str = Field(max_length=32, unique=True, index=True)
    display_name: str = Field(max_length=80)
    bio: str = Field(default="", max_length=1000)
    institution: str = Field(default="", max_length=120)
    # One line under the name on cards (match candidates, member lists).
    headline: str = Field(default="", max_length=60)
    avatar_media_id: uuid.UUID | None = Field(default=None, foreign_key="media_object.id", index=True)
    cover_media_id: uuid.UUID | None = Field(default=None, foreign_key="media_object.id", index=True)
    visibility: str = Field(default="PUBLIC", max_length=20)
    search_visible: bool = Field(default=False)
    recommend_visible: bool = Field(default=False)
    reply_history_visible: bool = Field(default=False)
    version: int = Field(default=1)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class PublicProfileTag(SQLModel, table=True):
    __tablename__ = "public_profile_tag"
    __table_args__ = (UniqueConstraint("user_id", "normalized_tag"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    text: str = Field(max_length=40)
    normalized_tag: str = Field(max_length=40)
    confirmed_at: datetime = Field(default_factory=utc_now)
