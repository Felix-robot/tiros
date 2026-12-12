import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy import CheckConstraint, Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.agent.models import utc_now
from app.core.config import settings


def media_file_path(media_id: uuid.UUID) -> Path:
    """Where an uploaded file lives under MEDIA_ROOT."""
    return Path(settings.MEDIA_ROOT) / media_id.hex[:2] / media_id.hex


def media_thumb_path(media_id: uuid.UUID, width: int, ext: str) -> Path:
    """A resized copy of an image, next to the original on the same volume."""
    return media_file_path(media_id).with_name(f"{media_id.hex}.w{width}.{ext}")


def remove_media_files(media_id: uuid.UUID) -> None:
    """Delete an uploaded file and every cached thumbnail of it."""
    original = media_file_path(media_id)
    original.unlink(missing_ok=True)
    if original.parent.is_dir():
        for thumb in original.parent.glob(f"{media_id.hex}.w*"):
            thumb.unlink(missing_ok=True)


class MediaObject(SQLModel, table=True):
    __tablename__ = "media_object"
    __table_args__ = (Index("ix_media_object_filename_trgm", "filename", postgresql_using="gin",
                            postgresql_ops={"filename": "gin_trgm_ops"}),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    owner_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    purpose: str = Field(default="POST_IMAGE", max_length=32)
    filename: str = Field(max_length=255)
    mime_type: str = Field(max_length=80)
    size_bytes: int
    sha256: str = Field(max_length=64)
    upload_token_hash: str = Field(max_length=64)
    expires_at: datetime
    status: str = Field(default="RESERVED", max_length=24, index=True)
    created_at: datetime = Field(default_factory=utc_now)
    uploaded_at: datetime | None = None


class PostMedia(SQLModel, table=True):
    __tablename__ = "content_post_media"
    __table_args__ = (
        UniqueConstraint("post_id", "media_id"),
        UniqueConstraint("post_id", "position"),
        UniqueConstraint("media_id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    post_id: uuid.UUID = Field(foreign_key="content_post.id", index=True)
    media_id: uuid.UUID = Field(foreign_key="media_object.id", index=True)
    position: int = Field(ge=0, le=3)
    created_at: datetime = Field(default_factory=utc_now)


class MessageAttachment(SQLModel, table=True):
    __tablename__ = "message_attachment"
    __table_args__ = (
        CheckConstraint("(community_message_id IS NOT NULL) <> (direct_message_id IS NOT NULL)",
                        name="ck_message_attachment_one_target"),
        UniqueConstraint("media_id"),
        UniqueConstraint("community_message_id", "position"),
        UniqueConstraint("direct_message_id", "position"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    media_id: uuid.UUID = Field(foreign_key="media_object.id", index=True)
    community_message_id: uuid.UUID | None = Field(
        default=None, foreign_key="community_message.id", index=True
    )
    direct_message_id: uuid.UUID | None = Field(
        default=None, foreign_key="direct_message.id", index=True
    )
    position: int = Field(ge=0, le=3)
    created_at: datetime = Field(default_factory=utc_now)
