"""attach controlled images to public profiles

Revision ID: s68ec5d6e7ff
Revises: r57db4c5d6ee
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "s68ec5d6e7ff"
down_revision = "r57db4c5d6ee"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("public_profile", sa.Column(
        "avatar_media_id", sa.Uuid(), sa.ForeignKey("media_object.id"), nullable=True,
    ))
    op.add_column("public_profile", sa.Column(
        "cover_media_id", sa.Uuid(), sa.ForeignKey("media_object.id"), nullable=True,
    ))
    op.create_index("ix_public_profile_avatar_media_id", "public_profile", ["avatar_media_id"])
    op.create_index("ix_public_profile_cover_media_id", "public_profile", ["cover_media_id"])


def downgrade() -> None:
    op.drop_index("ix_public_profile_cover_media_id", table_name="public_profile")
    op.drop_index("ix_public_profile_avatar_media_id", table_name="public_profile")
    op.drop_column("public_profile", "cover_media_id")
    op.drop_column("public_profile", "avatar_media_id")
