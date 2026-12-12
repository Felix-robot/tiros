"""merge PA sharing and community backend migration branches

Revision ID: h57f1a2b3c44
Revises: c83a5f9d102b, g46e9dbf8c77
"""

from collections.abc import Sequence

revision = "h57f1a2b3c44"
down_revision: tuple[str, str] = ("c83a5f9d102b", "g46e9dbf8c77")
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
