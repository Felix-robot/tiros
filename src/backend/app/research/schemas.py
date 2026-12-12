from typing import Literal

from pydantic import BaseModel


class WebResearchSourcePublic(BaseModel):
    n: int
    title: str
    url: str
    site: str | None
    published_at: str | None
    fetched_at: str


class RecommendedMember(BaseModel):
    user_id: str
    community_id: str
    name: str | None
    headline: str | None
    featured_tags: list[str]
    matched_terms: list[str]
    # From the person's public page, only when it is PUBLIC and
    # recommend_visible (and neither side blocked the other).
    handle: str | None = None
    avatar_media_id: str | None = None
    institution: str | None = None


class MemberRecommendation(BaseModel):
    count: int
    text: str
    confirm_text: str
    members: list[RecommendedMember]


class WebResearchCard(BaseModel):
    """Shape of AgentMessage.content_json when ``type == "web_research"``.

    Documented for the frontend; the backend writes it as plain JSON.
    """

    type: Literal["web_research"]
    version: int
    status: Literal["completed", "partial", "no_results", "failed", "quota_exceeded"]
    status_text: str
    question: str | None
    as_of: str
    as_of_text: str
    missing: list[str]
    sources: list[WebResearchSourcePublic]
    source_notice: str
    summary: str | None
    report: str | None
    cited: list[int]
    retryable: bool
    recommendation: MemberRecommendation | None = None


class WebResearchCardItem(BaseModel):
    """One research card in a conversation (历史里重新打开)."""

    message_id: str
    run_id: str | None
    seq: int
    created_at: str
    card: WebResearchCard


class WebSearchQuotaPublic(BaseModel):
    used: int
    limit: int
    remaining: int
    day: str
