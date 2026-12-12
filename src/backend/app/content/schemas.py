import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, field_validator, model_validator
from sqlmodel import Field, SQLModel

from app.stickers.content import clean_comment_json, clean_post_json

# PUBLIC 公开 · MUTUAL 互相关注可见 · SELF 仅自己 · ONLY 只给谁看 · EXCEPT 不给谁看
# (both take audience_user_ids). CONTACTS（旧的「仅联系人」）仍接受，存成 MUTUAL（12-12 合并）。
PostVisibility = Literal["PUBLIC", "CONTACTS", "MUTUAL", "SELF", "ONLY", "EXCEPT"]
POST_AUDIENCE_MAX = 200


class PostCreate(SQLModel):
    client_post_id: uuid.UUID
    channel_id: uuid.UUID | None = None
    # May be empty when the post carries stickers.
    body: str = Field(default="", max_length=10000)
    visibility: PostVisibility = "PUBLIC"
    audience_user_ids: list[uuid.UUID] = Field(default_factory=list, max_length=POST_AUDIENCE_MAX)
    # The author declares the post as AI-generated (labelled in the feed).
    ai_declared: bool = False
    # {"stickers": [...]} (app/stickers/content.py)
    content_json: Annotated[dict[str, object] | None, AfterValidator(clean_post_json)] = None

    @field_validator("visibility")
    @classmethod
    def merge_contacts(cls, value: str) -> str:
        return "MUTUAL" if value == "CONTACTS" else value

    @field_validator("audience_user_ids")
    @classmethod
    def unique_audience(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def audience_matches_visibility(self) -> Self:
        if self.visibility in ("ONLY", "EXCEPT"):
            if not self.audience_user_ids:
                raise ValueError("ONLY and EXCEPT posts need at least one audience user")
        elif self.audience_user_ids:
            raise ValueError("audience_user_ids is only allowed with ONLY or EXCEPT visibility")
        return self

    @field_validator("body")
    @classmethod
    def strip_body(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def text_or_stickers(self) -> Self:
        if not self.body and not self.content_json:
            raise ValueError("Post body cannot be blank")
        return self


class MediaPublic(SQLModel):
    id: uuid.UUID
    mime_type: str


class PostPublic(SQLModel):
    id: uuid.UUID
    author_id: uuid.UUID
    author_name: str
    author_handle: str | None
    channel_id: uuid.UUID | None
    body: str
    visibility: str
    # Only returned to the author, and only for ONLY / EXCEPT posts.
    audience_user_ids: list[uuid.UUID] | None = None
    version: int
    created_at: datetime
    like_count: int
    comment_count: int
    liked: bool
    bookmarked: bool
    topics: list[str]
    media: list[MediaPublic]
    ai_declared: bool = False
    content_json: dict[str, object] | None = None
    # Structured supply-and-demand tags extracted from recruiting/collaboration posts.
    supply_demand: dict[str, object] | None = None
    # From the author's PUBLIC page (null otherwise).
    author_avatar_media_id: uuid.UUID | None = None
    # 社群频道里管理员置顶的那条（只在该频道的第一页出现）
    pinned: bool = False
    author_institution: str | None = None
    # In list responses: pass the last item's cursor to get the next page.
    cursor: str | None = None


class CommentCreate(SQLModel):
    client_comment_id: uuid.UUID
    body: str = Field(min_length=1, max_length=3000)
    parent_id: uuid.UUID | None = None
    # One image: POST /media/uploads with purpose COMMENT_IMAGE, upload it,
    # then send its id here.
    media_id: uuid.UUID | None = None
    # A sticker or big-emoji marker, as in chat (app/stickers/content.py)
    content_json: Annotated[dict[str, object] | None, AfterValidator(clean_comment_json)] = None

    @field_validator("body")
    @classmethod
    def nonempty_body(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Comment body cannot be blank")
        return value


class CommentPublic(SQLModel):
    id: uuid.UUID
    post_id: uuid.UUID
    author_id: uuid.UUID
    parent_id: uuid.UUID | None
    body: str
    created_at: datetime
    like_count: int
    liked: bool
    author_display_name: str = ""
    author_handle: str | None = None
    author_avatar_media_id: uuid.UUID | None = None
    media: list[MediaPublic] = []
    content_json: dict[str, object] | None = None
    # A deleted comment that still has replies: body is 「该评论已删除」 and
    # media is empty. Deleted comments without replies are not listed.
    deleted: bool = False


class ChannelPublic(SQLModel):
    id: uuid.UUID
    slug: str
    name: str
    description: str
    category: str
    joined: bool
    member_count: int
    # 社群频道：所属社群（null = 官方频道）、我能不能置顶/删帖、置顶的帖子
    community_id: uuid.UUID | None = None
    community_name: str | None = None
    can_manage: bool = False
    pinned_post_id: uuid.UUID | None = None


class ChannelCreate(SQLModel):
    community_id: uuid.UUID
    name: str = Field(min_length=1, max_length=20)
    description: str = Field(default="", max_length=200)

    @field_validator("name", "description")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return " ".join(value.split())


class ChannelPin(SQLModel):
    post_id: uuid.UUID | None = None
