"""Stickers in posts and comments (the same pictures as in chat, app/stickers/messages.py).

- A post's content_json is {"stickers": [<sticker>, ...]} (1-4), shown under the text; the text may then be empty.
- A comment's content_json is a sticker or a big-emoji marker, exactly as a chat message's
  (content = the label "[收到]" / "[贴纸]", or the emoji themselves).
<sticker> is {"type": "sticker", "pack": "tiro" | "emoji", "id": ...} or {"type": "sticker", "media_id": ...}.
A user sticker (media_id) must be the author's own or saved; a ContentSticker row then lets everyone who can see
the post / comment load the picture (app/stickers/access.py).
"""

import uuid
from typing import NoReturn

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, select

from app.stickers.messages import (
    StickerContent,
    check_sticker_message,
    clean_sticker_json,
)
from app.stickers.models import ContentSticker

POST_STICKERS_MAX = 4


class PostStickers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stickers: list[StickerContent] = Field(min_length=1, max_length=POST_STICKERS_MAX)


def clean_post_json(value: dict[str, object] | None) -> dict[str, object] | None:
    if value is None:
        return None
    return PostStickers.model_validate(value).model_dump(mode="json", exclude_none=True)


def clean_comment_json(value: dict[str, object] | None) -> dict[str, object] | None:
    if value is None:
        return None
    if not isinstance(value, dict) or value.get("type") not in ("sticker", "big_emoji"):
        raise ValueError("content_json of a comment is a sticker or big_emoji")
    return clean_sticker_json(value)


def _fail(code: str, message: str, status_code: int) -> NoReturn:
    raise HTTPException(status_code=status_code, detail={"code": code, "message": message})


def post_sticker_media(session: Session, actor_id: uuid.UUID, content_json: dict[str, object] | None) -> list[uuid.UUID]:
    """Check the user stickers of a new post; returns their media ids to link."""
    out: list[uuid.UUID] = []
    for item in (content_json or {}).get("stickers", []):  # type: ignore[union-attr]
        media_id = check_sticker_message(session, actor_id, "", item, _fail)  # type: ignore[arg-type]
        if media_id is not None and media_id not in out:
            out.append(media_id)
    return out


def comment_sticker_media(
    session: Session, actor_id: uuid.UUID, body: str, content_json: dict[str, object] | None
) -> uuid.UUID | None:
    return check_sticker_message(session, actor_id, body, content_json, _fail)


def link_content_stickers(
    session: Session, media_ids: list[uuid.UUID], *, post_id: uuid.UUID | None = None,
    comment_id: uuid.UUID | None = None,
) -> None:
    for media_id in media_ids:
        session.add(ContentSticker(media_id=media_id, post_id=post_id, comment_id=comment_id))


def has_content_refs(session: Session, media_id: uuid.UUID) -> bool:
    return session.exec(select(ContentSticker.id).where(ContentSticker.media_id == media_id)).first() is not None
