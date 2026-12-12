"""Request/response models for the Tiros personal page.

Every limit is enforced here with an explicit 422 (产品文档包 4.2 验收 4:
"超出字数或条数上限：给出明确提示，不静默截断").
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

StartupStatus = Literal["探索方向", "寻找想法", "组建团队", "已有项目"]
ProjectProgress = Literal["想法", "验证中", "开发中", "已上线"]
HelpOption = Literal["找合伙人", "招募成员", "找用户", "求建议", "求资源"]
CardsVisibility = Literal["PUBLIC", "PRIVATE"]
InsightCategory = Literal["STYLE", "INTEREST"]
InsightVisibility = Literal["PUBLIC", "PRIVATE", "CONTACTS"]

BOARD_SUMMARY_MAX_CHARS = 300
PROJECT_MAX_CHARS = 30
ROLE_MAX_CHARS = 30
HELP_NOTE_MAX_CHARS = 300
OFFER_ITEMS_MAX = 5
OFFER_ITEM_MAX_CHARS = 200
TAGS_MAX = 10
FEATURED_TAGS_MAX = 3
TAG_MAX_CHARS = 20


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


class DoingBoard(BaseModel):
    """正在做什么."""

    summary: str | None = Field(default=None, max_length=BOARD_SUMMARY_MAX_CHARS)
    status: StartupStatus | None = None
    project: str | None = Field(default=None, max_length=PROJECT_MAX_CHARS)
    progress: ProjectProgress | None = None
    role: str | None = Field(default=None, max_length=ROLE_MAX_CHARS)

    @field_validator("summary", "project", "role", mode="before")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return _clean(value) if isinstance(value, str) or value is None else value


class HelpWantedBoard(BaseModel):
    """希望获得什么帮助."""

    options: list[HelpOption] = Field(default_factory=list, max_length=5)
    note: str | None = Field(default=None, max_length=HELP_NOTE_MAX_CHARS)

    @field_validator("note", mode="before")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return _clean(value) if isinstance(value, str) or value is None else value

    @field_validator("options")
    @classmethod
    def _unique(cls, value: list[HelpOption]) -> list[HelpOption]:
        return list(dict.fromkeys(value))


class OfferItem(BaseModel):
    text: str = Field(min_length=1, max_length=OFFER_ITEM_MAX_CHARS)
    url: str | None = Field(default=None, max_length=2048)

    @field_validator("text", mode="before")
    @classmethod
    def _strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("url", mode="before")
    @classmethod
    def _check_url(cls, value: object) -> object:
        if value is None:
            return None
        if not isinstance(value, str):
            return value
        url = value.strip()
        if not url:
            return None
        if not url.lower().startswith(("http://", "https://")):
            raise ValueError("链接需以 http:// 或 https:// 开头")
        return url


class CanOfferBoard(BaseModel):
    """我能提供什么帮助: primary free-form summary plus optional structured lists (<=5 items each)."""

    summary: str | None = Field(default=None, max_length=BOARD_SUMMARY_MAX_CHARS)
    projects: list[OfferItem] = Field(default_factory=list, max_length=OFFER_ITEMS_MAX)
    competitions: list[OfferItem] = Field(
        default_factory=list, max_length=OFFER_ITEMS_MAX
    )
    internships: list[OfferItem] = Field(
        default_factory=list, max_length=OFFER_ITEMS_MAX
    )
    works: list[OfferItem] = Field(default_factory=list, max_length=OFFER_ITEMS_MAX)

    @field_validator("summary", mode="before")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        return _clean(value) if isinstance(value, str) or value is None else value


class ProfileCards(BaseModel):
    doing: DoingBoard = Field(default_factory=DoingBoard)
    help_wanted: HelpWantedBoard = Field(default_factory=HelpWantedBoard)
    can_offer: CanOfferBoard = Field(default_factory=CanOfferBoard)

    def has_no_content(self) -> bool:
        doing = self.doing
        offer = self.can_offer
        return not any(
            [
                doing.summary,
                doing.status,
                doing.project,
                doing.progress,
                doing.role,
                self.help_wanted.options,
                self.help_wanted.note,
                offer.summary,
                offer.projects,
                offer.competitions,
                offer.internships,
                offer.works,
            ]
        )


class ProfileCardsUpdate(ProfileCards):
    visibility: CardsVisibility = "PUBLIC"


class ProfileCardsPublic(ProfileCards):
    visibility: CardsVisibility
    is_empty: bool
    version: int


def _normalize_tag(value: str) -> str:
    return " ".join(value.split())


class ProfileTagsUpdate(BaseModel):
    tags: list[str] = Field(default_factory=list, max_length=TAGS_MAX)
    featured: list[str] = Field(default_factory=list, max_length=FEATURED_TAGS_MAX)

    @field_validator("tags", "featured")
    @classmethod
    def _normalize(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for raw in values:
            tag = _normalize_tag(raw)
            if not tag:
                raise ValueError("标签不能为空")
            if len(tag) > TAG_MAX_CHARS:
                raise ValueError(f"每个标签最多 {TAG_MAX_CHARS} 个字")
            if tag.casefold() not in {item.casefold() for item in cleaned}:
                cleaned.append(tag)
        return cleaned

    @model_validator(mode="after")
    def _featured_subset(self) -> ProfileTagsUpdate:
        known = {tag.casefold() for tag in self.tags}
        missing = [tag for tag in self.featured if tag.casefold() not in known]
        if missing:
            raise ValueError("代表标签必须是已选标签")
        return self


class ProfileTagsPublic(BaseModel):
    tags: list[str]
    featured: list[str]
    version: int


class TagLibraryPublic(BaseModel):
    direction: list[str]
    skill: list[str]
    identity: list[str]
    max_tags: int = TAGS_MAX
    max_featured: int = FEATURED_TAGS_MAX


class ProfileInsightPublic(BaseModel):
    id: UUID
    category: InsightCategory
    text: str
    status: Literal["PENDING", "CONFIRMED"]
    visibility: InsightVisibility
    created_at: datetime
    updated_at: datetime
    version: int


class ProfileInsightsMine(BaseModel):
    """Owner view: all items incl. pending, plus the empty/pending copy."""

    items: list[ProfileInsightPublic]
    pending_count: int
    user_message_count: int
    messages_needed: int = Field(
        description="User messages still needed before the first generation."
    )
    hint: str | None = Field(
        description="再多聊几次，Tiro 会更了解你 / 待确认提示, ready to display."
    )


class ProfileInsightDecision(BaseModel):
    """确认公开 / 仅自己可见 (删除 uses DELETE)."""

    visibility: InsightVisibility


class ProfileInsightEdit(BaseModel):
    text: str = Field(min_length=1, max_length=20)
    visibility: InsightVisibility | None = None

    @field_validator("text", mode="before")
    @classmethod
    def _strip(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class PublicInsight(BaseModel):
    id: UUID
    category: InsightCategory
    text: str


class PersonPagePublic(BaseModel):
    """What another user may see on someone's personal page.

    Fields the viewer is not allowed to see are absent (null/empty) in the
    API response itself, not merely hidden by the client.
    """

    user_id: UUID
    full_name: str | None
    display_name: str = ""
    headline: str | None
    is_self: bool
    tags: list[str]
    featured_tags: list[str]
    cards: ProfileCards | None
    cards_hidden: bool
    insights: list[PublicInsight]
    empty_hint: str | None
