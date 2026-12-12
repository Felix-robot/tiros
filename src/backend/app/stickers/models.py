import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.agent.models import utc_now


class UserSticker(SQLModel, table=True):
    """A sticker a user saved (收藏): their own upload, or one they favourited from a message.
    Several users may save the same media object; it stays owned by whoever uploaded it."""

    __tablename__ = "user_sticker"
    __table_args__ = (
        UniqueConstraint("user_id", "media_id"),
        Index("ix_user_sticker_user_position", "user_id", "position"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    media_id: uuid.UUID = Field(foreign_key="media_object.id", index=True)
    position: int = Field(default=0)
    created_at: datetime = Field(default_factory=utc_now)


class MessageSticker(SQLModel, table=True):
    """A user sticker (media) sent in a message. Unlike MessageAttachment one media object may be sent in
    many messages; whoever can read one of those messages can load the picture."""

    __tablename__ = "message_sticker"
    __table_args__ = (
        CheckConstraint("(community_message_id IS NOT NULL) <> (direct_message_id IS NOT NULL)",
                        name="ck_message_sticker_one_target"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    media_id: uuid.UUID = Field(foreign_key="media_object.id", index=True)
    community_message_id: uuid.UUID | None = Field(
        default=None, foreign_key="community_message.id", index=True, unique=True
    )
    direct_message_id: uuid.UUID | None = Field(
        default=None, foreign_key="direct_message.id", index=True, unique=True
    )
    created_at: datetime = Field(default_factory=utc_now)


class ContentSticker(SQLModel, table=True):
    """A user sticker (media) in a post or a comment. Whoever can see that post / comment can load the picture."""

    __tablename__ = "content_sticker"
    __table_args__ = (
        CheckConstraint("(post_id IS NOT NULL) <> (comment_id IS NOT NULL)", name="ck_content_sticker_one_target"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    media_id: uuid.UUID = Field(foreign_key="media_object.id", index=True)
    post_id: uuid.UUID | None = Field(default=None, foreign_key="content_post.id", index=True)
    comment_id: uuid.UUID | None = Field(default=None, foreign_key="content_comment.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)
