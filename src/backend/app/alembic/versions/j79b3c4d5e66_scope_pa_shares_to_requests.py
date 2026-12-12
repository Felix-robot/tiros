"""scope PA shares to public requests

Revision ID: j79b3c4d5e66
Revises: i68a2b3c4d55
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "j79b3c4d5e66"
down_revision = "i68a2b3c4d55"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("pa_share") as batch:
        batch.drop_index("ix_pa_share_owner_id")
        batch.add_column(sa.Column("request_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_pa_share_request",
            "demand_request",
            ["request_id"],
            ["id"],
        )
        batch.create_index("ix_pa_share_owner_id", ["owner_id"], unique=False)
        batch.create_unique_constraint(
            "uq_pa_share_request", ["owner_id", "request_id"]
        )
    op.create_index(
        "uq_pa_share_general",
        "pa_share",
        ["owner_id"],
        unique=True,
        postgresql_where=sa.text("request_id IS NULL"),
        sqlite_where=sa.text("request_id IS NULL"),
    )


def downgrade() -> None:
    duplicate_owner = op.get_bind().execute(
        sa.text(
            "SELECT owner_id FROM pa_share GROUP BY owner_id HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).scalar_one_or_none()
    if duplicate_owner is not None:
        raise RuntimeError(
            "Cannot downgrade while an owner has multiple PA shares; merge them first"
        )
    op.drop_index("uq_pa_share_general", table_name="pa_share")
    with op.batch_alter_table("pa_share") as batch:
        batch.drop_constraint("uq_pa_share_request", type_="unique")
        batch.drop_index("ix_pa_share_owner_id")
        batch.drop_constraint("fk_pa_share_request", type_="foreignkey")
        batch.drop_column("request_id")
        batch.create_index("ix_pa_share_owner_id", ["owner_id"], unique=True)
