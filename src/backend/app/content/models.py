import uuid
from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, Column, Index, Text, UniqueConstraint
from sqlalchemy import false as sa_false
from sqlmodel import Field, SQLModel

from app.agent.models import utc_now


class Channel(SQLModel, table=True):
    __tablename__ = "content_channel"

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    slug: str = Field(max_length=80, unique=True, index=True)
    name: str = Field(max_length=80)
    description: str = Field(default="", max_length=500)
    category: str = Field(default="GENERAL", max_length=40)
    status: str = Field(default="ACTIVE", max_length=20)
    created_at: datetime = Field(default_factory=utc_now)
    # 社群频道（付费组织开的，一个社群一个）；null = 官方频道（按主题自动收录）。
    community_id: uuid.UUID | None = Field(default=None, foreign_key="community.id", unique=True, index=True)
    created_by: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    # 社群频道管理员置顶的帖子
    pinned_post_id: uuid.UUID | None = Field(default=None)


class PostChannelTag(SQLModel, table=True):
    """帖子按内容归到的官方频道（app/content/channel_topics.py）。"""

    __tablename__ = "content_post_channel_tag"
    __table_args__ = (UniqueConstraint("post_id", "channel_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    post_id: uuid.UUID = Field(foreign_key="content_post.id", index=True)
    channel_id: uuid.UUID = Field(foreign_key="content_channel.id", index=True)


class ChannelMembership(SQLModel, table=True):
    __tablename__ = "content_channel_membership"
    __table_args__ = (UniqueConstraint("channel_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    channel_id: uuid.UUID = Field(foreign_key="content_channel.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class Post(SQLModel, table=True):
    __tablename__ = "content_post"
    __table_args__ = (
        UniqueConstraint("author_id", "client_post_id"),
        Index("ix_content_post_feed", "created_at", "id"),
        Index("ix_content_post_body_trgm", "body", postgresql_using="gin",
              postgresql_ops={"body": "gin_trgm_ops"}),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    author_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    client_post_id: uuid.UUID
    channel_id: uuid.UUID | None = Field(default=None, foreign_key="content_channel.id", index=True)
    body: str = Field(sa_column=Column(Text, nullable=False))
    visibility: str = Field(default="PUBLIC", max_length=20)
    status: str = Field(default="PUBLISHED", max_length=20)
    # The author declared the post AI-generated (AI 生成内容标识).
    ai_declared: bool = Field(default=False, sa_column_kwargs={"server_default": sa_false()})
    version: int = Field(default=1)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    # Set with status DELETED; the body is purged DELETED_CONTENT_PURGE_DAYS later.
    deleted_at: datetime | None = None
    # {"stickers": [<sticker>, ...]} (app/stickers/content.py), shown under the text; null for ordinary posts.
    content_json: dict[str, object] | None = Field(default=None, sa_column=Column(JSON(none_as_null=True), nullable=True))


class Comment(SQLModel, table=True):
    __tablename__ = "content_comment"
    __table_args__ = (UniqueConstraint("post_id", "author_id", "client_comment_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    post_id: uuid.UUID = Field(foreign_key="content_post.id", index=True)
    author_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    client_comment_id: uuid.UUID
    parent_id: uuid.UUID | None = Field(default=None, foreign_key="content_comment.id")
    body: str = Field(sa_column=Column(Text, nullable=False))
    status: str = Field(default="PUBLISHED", max_length=20)
    # At most one image (MediaObject purpose COMMENT_IMAGE).
    media_id: uuid.UUID | None = Field(
        default=None, foreign_key="media_object.id", unique=True
    )
    created_at: datetime = Field(default_factory=utc_now)
    deleted_at: datetime | None = None
    # A sticker comment or a big-emoji marker, as in chat (app/stickers/messages.py); null otherwise.
    content_json: dict[str, object] | None = Field(default=None, sa_column=Column(JSON(none_as_null=True), nullable=True))


class PostReaction(SQLModel, table=True):
    __tablename__ = "content_post_reaction"
    __table_args__ = (UniqueConstraint("post_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    post_id: uuid.UUID = Field(foreign_key="content_post.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)


class CommentReaction(SQLModel, table=True):
    __tablename__ = "content_comment_reaction"
    __table_args__ = (UniqueConstraint("comment_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    comment_id: uuid.UUID = Field(foreign_key="content_comment.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)


class PostBookmark(SQLModel, table=True):
    __tablename__ = "content_post_bookmark"
    __table_args__ = (UniqueConstraint("post_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    post_id: uuid.UUID = Field(foreign_key="content_post.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    created_at: datetime = Field(default_factory=utc_now)


class PostTopic(SQLModel, table=True):
    __tablename__ = "content_post_topic"
    __table_args__ = (UniqueConstraint("post_id", "slug"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    post_id: uuid.UUID = Field(foreign_key="content_post.id", index=True)
    slug: str = Field(max_length=40, index=True)


class ContentReport(SQLModel, table=True):
    __tablename__ = "content_post_report"
    __table_args__ = (
        UniqueConstraint("reporter_id", "post_id", "reason_code"),
        UniqueConstraint("reporter_id", "comment_id", "reason_code"),
        CheckConstraint("(post_id IS NULL) <> (comment_id IS NULL)", name="ck_content_report_one_target"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    reporter_id: uuid.UUID = Field(foreign_key="user.id", index=True)
    post_id: uuid.UUID | None = Field(default=None, foreign_key="content_post.id", index=True)
    comment_id: uuid.UUID | None = Field(default=None, foreign_key="content_comment.id", index=True)
    reason_code: str = Field(max_length=40, index=True)
    details: str = Field(default="", max_length=2000)
    status: str = Field(default="OPEN", max_length=20, index=True)
    resolution: str | None = Field(default=None, max_length=20)
    resolved_by: uuid.UUID | None = Field(default=None, foreign_key="user.id")
    created_at: datetime = Field(default_factory=utc_now)
    resolved_at: datetime | None = None
    version: int = Field(default=1)


class PostAudience(SQLModel, table=True):
    """Explicit audience of an ONLY (只给谁看) or EXCEPT (不给谁看) post."""

    __tablename__ = "content_post_audience"
    __table_args__ = (UniqueConstraint("post_id", "user_id"),)

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    post_id: uuid.UUID = Field(foreign_key="content_post.id", index=True)
    user_id: uuid.UUID = Field(foreign_key="user.id", index=True)


class Follow(SQLModel, table=True):
    """One-way follow (关注). Two rows in opposite directions make a mutual follow (互关)."""

    __tablename__ = "user_follow"
    __table_args__ = (
        UniqueConstraint("follower_id", "followee_id"),
        CheckConstraint("follower_id <> followee_id", name="ck_user_follow_not_self"),
        Index("ix_user_follow_followee_created", "followee_id", "created_at", "id"),
        Index("ix_user_follow_follower_created", "follower_id", "created_at", "id"),
    )

    id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    follower_id: uuid.UUID = Field(foreign_key="user.id")
    followee_id: uuid.UUID = Field(foreign_key="user.id")
    created_at: datetime = Field(default_factory=utc_now)
