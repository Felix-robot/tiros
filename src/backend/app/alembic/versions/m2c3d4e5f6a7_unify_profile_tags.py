"""Unify tags: persona ``profile.tags`` is the one list

The V6 public tags (``public_profile_tag``) and the persona tags were two
separate lists. From now on ``profile.tags`` is the source and the public tag
rows mirror it. This merges each user's public tags into ``profile.tags``
(existing persona tags first, then public ones; max 10, each at most 20 字;
a profile row is created when the user had none) and rebuilds the mirror.
Public tags that do not fit (11th and later, or longer than 20 字) are dropped
from the mirror, as the app would do on the next tag change.

Revision ID: m2c3d4e5f6a7
Revises: f0a1b2c3d4e6
"""

import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "m2c3d4e5f6a7"
down_revision = "f0a1b2c3d4e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TAGS_MAX = 10
TAG_MAX_CHARS = 20


def _as_list(value: Any) -> list[Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return value if isinstance(value, list) else []


def upgrade() -> None:
    bind = op.get_bind()
    profile = sa.table(
        "profile",
        sa.column("id", sa.Uuid()),
        sa.column("owner_id", sa.Uuid()),
        sa.column("skills", sa.JSON()),
        sa.column("cards", sa.JSON()),
        sa.column("cards_visibility", sa.String()),
        sa.column("tags", sa.JSON()),
        sa.column("featured_tags", sa.JSON()),
        sa.column("version", sa.Integer()),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_at", sa.DateTime()),
    )
    public_tag = sa.table(
        "public_profile_tag",
        sa.column("id", sa.Uuid()),
        sa.column("user_id", sa.Uuid()),
        sa.column("text", sa.String()),
        sa.column("normalized_tag", sa.String()),
        sa.column("confirmed_at", sa.DateTime()),
    )
    public_by_user: dict[Any, list[tuple[Any, str, str]]] = {}
    for tag_id, user_id, text, normalized, _ in bind.execute(
        sa.select(public_tag).order_by(public_tag.c.confirmed_at, public_tag.c.id)
    ).fetchall():
        public_by_user.setdefault(user_id, []).append((tag_id, text, normalized))

    profiles = {
        row.owner_id: row
        for row in bind.execute(
            sa.select(profile.c.id, profile.c.owner_id, profile.c.tags)
        ).fetchall()
    }
    now = datetime.now(UTC)
    for user_id in set(public_by_user) | set(profiles):
        row = profiles.get(user_id)
        tags = [str(tag) for tag in _as_list(row.tags)] if row else []
        seen = {tag.casefold() for tag in tags}
        for _, text, _ in public_by_user.get(user_id, []):
            tag = " ".join(text.split())
            if (
                len(tags) >= TAGS_MAX
                or not tag
                or len(tag) > TAG_MAX_CHARS
                or tag.casefold() in seen
            ):
                continue
            seen.add(tag.casefold())
            tags.append(tag)
        if row is None:
            if not tags:
                continue
            bind.execute(
                profile.insert().values(
                    id=uuid.uuid4(), owner_id=user_id, skills=[], cards={},
                    cards_visibility="PUBLIC", tags=tags, featured_tags=[],
                    version=1, created_at=now, updated_at=now,
                )
            )
        elif tags != _as_list(row.tags):
            bind.execute(
                profile.update().where(profile.c.id == row.id).values(tags=tags)
            )
        wanted = {tag.casefold(): tag for tag in tags}
        kept: set[str] = set()
        for tag_id, _, normalized in public_by_user.get(user_id, []):
            if normalized in wanted and normalized not in kept:
                kept.add(normalized)
                bind.execute(
                    public_tag.update().where(public_tag.c.id == tag_id)
                    .values(text=wanted[normalized])
                )
            else:
                bind.execute(public_tag.delete().where(public_tag.c.id == tag_id))
        for normalized, text in wanted.items():
            if normalized not in kept:
                bind.execute(
                    public_tag.insert().values(
                        id=uuid.uuid4(), user_id=user_id, text=text,
                        normalized_tag=normalized, confirmed_at=now,
                    )
                )


def downgrade() -> None:
    # Data-only merge; nothing to undo structurally.
    pass
