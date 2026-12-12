"""Copy the old 技能标签 (profile.skills) into the new profile tags

Existing users had their tags in ``skills``; the personal page and matching
now read ``tags``. Without this copy their tags would vanish from the page.
Only profiles whose ``tags`` is still empty are touched, so it is safe to run
after people started editing tags. ``skills`` is left as it was.

Revision ID: l9b2c3d4e5f6
Revises: k8a1c2d3e4f5
"""

import json
from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "l9b2c3d4e5f6"
down_revision = "k8a1c2d3e4f5"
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


def _tags_from_skills(skills: list[Any]) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for raw in skills:
        tag = " ".join(str(raw).split())
        if not tag or len(tag) > TAG_MAX_CHARS or tag.casefold() in seen:
            continue
        seen.add(tag.casefold())
        tags.append(tag)
        if len(tags) == TAGS_MAX:
            break
    return tags


def upgrade() -> None:
    bind = op.get_bind()
    profile = sa.table(
        "profile",
        sa.column("id", sa.Uuid()),
        sa.column("skills", sa.JSON()),
        sa.column("tags", sa.JSON()),
    )
    rows = bind.execute(sa.select(profile.c.id, profile.c.skills, profile.c.tags))
    for profile_id, skills, tags in rows.fetchall():
        if _as_list(tags):
            continue
        copied = _tags_from_skills(_as_list(skills))
        if copied:
            bind.execute(
                profile.update().where(profile.c.id == profile_id).values(tags=copied)
            )


def downgrade() -> None:
    # Data copy only; the tags column itself belongs to k8a1c2d3e4f5.
    pass
