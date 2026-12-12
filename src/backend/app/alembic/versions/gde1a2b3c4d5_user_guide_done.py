"""新手引导看完记在账号上（12-12）

已有账号都算看过（他们之前已经看过一遍）。

Revision ID: gde1a2b3c4d5
Revises: chn3a1b2c3d4
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "gde1a2b3c4d5"
down_revision = "chn3a1b2c3d4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user", sa.Column("guide_done_at", sa.DateTime(), nullable=True))
    op.execute(sa.text('UPDATE "user" SET guide_done_at = CURRENT_TIMESTAMP'))


def downgrade() -> None:
    op.drop_column("user", "guide_done_at")
