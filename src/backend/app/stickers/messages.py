"""Sticker and big-emoji messages (groups and direct messages share the format).

content_json of a message is one of:
- {"type": "sticker", "pack": "tiro" | "emoji", "id": "<id in app/stickers/builtin.py>"}
  a built-in sticker; the client draws it from its own assets (frontend/src/tiros/stickers/catalog.ts).
- {"type": "sticker", "media_id": "<uuid>"}
  a user sticker: media the sender uploaded or saved (UserSticker). The server records a MessageSticker row,
  so everyone who can read the message can load /media/<id>.
- {"type": "big_emoji"}
  the text is only 1-3 emoji and/or [小圆脸] codes; clients show it large (animated Noto for emoji).
content stays the plain-text fallback for previews, search and old clients: "[贴纸]", the caption
("[收到]"), or the emoji themselves. A sticker message's content is at most 32 characters.
"""

import uuid
from collections.abc import Callable
from typing import Literal, NoReturn

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlmodel import Session, select

from app.content.media import MediaObject
from app.stickers.builtin import PACKS
from app.stickers.models import MessageSticker, UserSticker

STICKER_TEXT_MAX = 32
BIG_EMOJI_MAX = 3


class StickerContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["sticker"]
    pack: Literal["tiro", "emoji"] | None = None
    id: str | None = Field(default=None, min_length=1, max_length=64)
    media_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def one_source(self) -> StickerContent:
        if self.media_id is not None:
            if self.pack is not None or self.id is not None:
                raise ValueError("A sticker is either built-in (pack, id) or a media_id")
        elif self.pack is None or self.id is None or self.id not in PACKS[self.pack]:
            raise ValueError("Unknown sticker")
        return self


class BigEmojiContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["big_emoji"]


def clean_sticker_json(value: dict[str, object] | None) -> dict[str, object] | None:
    """Check the shape of sticker / big_emoji content_json; other types pass through unchanged."""
    if not isinstance(value, dict):
        return value
    kind = value.get("type")
    if kind == "sticker":
        return StickerContent.model_validate(value).model_dump(mode="json", exclude_none=True)
    if kind == "big_emoji":
        return BigEmojiContent.model_validate(value).model_dump(mode="json")
    return value


_MODIFIERS = {0x200D, 0xFE0E, 0xFE0F, 0x20E3}


def _is_emoji_base(cp: int) -> bool:
    return (
        0x1F000 <= cp <= 0x1FAFF
        or 0x2600 <= cp <= 0x27BF
        or 0x2300 <= cp <= 0x23FF
        or 0x2B00 <= cp <= 0x2BFF
        or 0x2190 <= cp <= 0x21FF
        or 0x25A0 <= cp <= 0x25FF
        or cp in {0x00A9, 0x00AE, 0x203C, 0x2049, 0x2122, 0x2139, 0x24C2, 0x2934, 0x2935, 0x3030, 0x303D,
                  0x3297, 0x3299}
    )


def big_emoji_count(text: str) -> int | None:
    """How many emoji the text is made of, or None if it holds anything else."""
    count = 0
    joined = False  # the previous character was a zero-width joiner: this one is part of the same emoji
    regional = 0
    for ch in text:
        cp = ord(ch)
        if ch.isspace():
            joined = False
            continue
        if cp in _MODIFIERS or 0x1F3FB <= cp <= 0x1F3FF or 0xE0020 <= cp <= 0xE007F:
            joined = cp == 0x200D
            continue
        if 0x1F1E6 <= cp <= 0x1F1FF:  # flags are pairs of regional indicators
            regional += 1
            if regional % 2 == 1:
                count += 1
            continue
        if not _is_emoji_base(cp):
            return None
        if not joined:
            count += 1
        joined = False
    return count or None


Fail = Callable[[str, str, int], NoReturn]


def check_sticker_message(
    session: Session, actor_id: uuid.UUID, content: str, content_json: dict[str, object] | None, fail: Fail
) -> uuid.UUID | None:
    """Check a message before it is stored; returns the user sticker's media id to link, if any."""
    if not content_json:
        return None
    kind = content_json.get("type")
    if kind == "big_emoji":
        count = big_emoji_count(content)
        if count is None or count > BIG_EMOJI_MAX:
            fail("BIG_EMOJI_INVALID", "Big emoji messages hold 1-3 emoji only", 422)
        return None
    if kind != "sticker":
        return None
    if len(content) > STICKER_TEXT_MAX:
        fail("STICKER_TEXT_TOO_LONG", "A sticker message's text is a short label", 422)
    raw = content_json.get("media_id")
    if raw is None:
        return None
    media_id = uuid.UUID(str(raw))
    media = session.get(MediaObject, media_id)
    saved = session.exec(select(UserSticker.id).where(
        UserSticker.user_id == actor_id, UserSticker.media_id == media_id
    )).first()
    if media is None or media.purpose != "STICKER" or media.status != "READY" or (
        media.owner_id != actor_id and saved is None
    ):
        fail("STICKER_NOT_FOUND", "Sticker not found", 404)
    return media_id


def link_sticker(
    session: Session, media_id: uuid.UUID | None, *, community_message_id: uuid.UUID | None = None,
    direct_message_id: uuid.UUID | None = None,
) -> None:
    if media_id is not None:
        session.add(MessageSticker(media_id=media_id, community_message_id=community_message_id,
                                   direct_message_id=direct_message_id))


def validate_direct_json(value: dict[str, object] | None) -> dict[str, object] | None:
    """Direct messages carry a share card, a sticker or a big-emoji marker; anything else is rejected."""
    from app.messaging.share import validate_share_json

    if isinstance(value, dict) and value.get("type") in ("sticker", "big_emoji"):
        return clean_sticker_json(value)
    return validate_share_json(value)
