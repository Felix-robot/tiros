"""Shared posts, profiles and groups inside chat messages.

A share travels as readable text (``[分享] 标题\\n链接\\n附言``) plus, where the
chat keeps it, a structured ``content_json`` card ``{"type": "share", ...}``.
Everything that shows a message to a person or a model (reply previews,
search results, Tiro summaries) goes through :func:`message_display_text`, so
the raw link never shows up as the message itself.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

TITLE_MAX = 40
KIND_LABEL = {"post": "帖子", "profile": "个人主页", "group": "群聊"}

_URL = re.compile(r"https?://[^\s<>\"'）)】]+")
_LEGACY_PREFIX = "[分享]"
_LINKISH = re.compile(
    r"://|^[\w.-]+(:\d+)?/|[?&](post|profile|join)=|[0-9a-f]{8}-[0-9a-f]{4}-",
    re.IGNORECASE,
)


def clean_title(value: str, limit: int = TITLE_MAX) -> str:
    """One line, trimmed, at most ``limit`` characters (with an ellipsis)."""
    text = re.sub(r"\s+", " ", value or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


class ShareCard(BaseModel):
    type: Literal["share"]
    kind: Literal["post", "profile", "group"]
    id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    sub: str = Field(default="", max_length=200)
    link: str = Field(min_length=8, max_length=500, pattern=r"^https?://\S+$")
    note: str = Field(default="", max_length=2000)
    # Implicit AI label (《人工智能生成合成内容标识办法》): the shared thing is AI-generated.
    ai_generated: bool = False

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        cleaned = clean_title(value)
        if not cleaned:
            raise ValueError("分享的标题不能为空")
        return cleaned

    @field_validator("sub")
    @classmethod
    def _sub(cls, value: str) -> str:
        # Never a bare address as the card's second line.
        if _LINKISH.search(value or ""):
            return ""
        return clean_title(value, 80)


def validate_share_json(value: dict[str, object] | None) -> dict[str, object] | None:
    """Direct messages only carry share cards: anything else is rejected."""
    if not value:
        return None
    return ShareCard.model_validate(value).model_dump()


def clean_group_json(value: dict[str, object]) -> dict[str, object]:
    """Group messages keep other card types; a share card is checked and its title cleaned."""
    if isinstance(value, dict) and value.get("type") == "share":
        return ShareCard.model_validate(value).model_dump()
    return value


def parse_share(
    content: str, content_json: dict[str, object] | None = None
) -> dict[str, str] | None:
    """The share in a message: the stored card, or the legacy text form
    (tolerates titles that ran over several lines)."""
    if content_json and content_json.get("type") == "share":
        try:
            card = ShareCard.model_validate(content_json)
            return {"kind": card.kind, "title": card.title, "note": card.note}
        except ValueError:
            pass
    text = (content or "").strip()
    if not text.startswith(_LEGACY_PREFIX):
        return None
    lines = text[len(_LEGACY_PREFIX) :].split("\n")
    for i, line in enumerate(lines):
        match = _URL.fullmatch(line.strip())
        if not match:
            continue
        link = match.group(0)
        kind = (
            "post"
            if re.search(r"[?&]post=", link)
            else "group"
            if re.search(r"/join/|[?&]join=", link)
            else "profile"
            if re.search(r"/u/|[?&]profile=", link)
            else None
        )
        title = clean_title(" ".join(lines[:i]))
        if kind is None or not title:
            return None
        return {"kind": kind, "title": title, "note": "\n".join(lines[i + 1 :]).strip()}
    return None


def strip_links(text: str) -> str:
    return _URL.sub("[链接]", text or "")


def message_display_text(
    content: str, content_json: dict[str, object] | None = None, *, links: bool = True
) -> str:
    """What a message says to a person: 「[帖子] 标题」 for a share (plus the
    note), otherwise the text (with links replaced when ``links`` is False)."""
    share = parse_share(content, content_json)
    if share:
        label = f"[{KIND_LABEL[share['kind']]}] {share['title']}"
        return f"{label} {share['note']}".strip() if share["note"] else label
    return content if links else strip_links(content)
