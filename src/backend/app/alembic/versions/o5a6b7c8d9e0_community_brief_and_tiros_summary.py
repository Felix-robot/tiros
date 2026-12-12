"""Project brief per community and Tiros room summaries

- community_brief (项目说明: goal, roles needed, requirements, progress, links)
- community_message.kind (USER, or TIROS_SUMMARY for Tiros room summaries)

Revision ID: o5a6b7c8d9e0
Revises: n4e5f6a7b8c9
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "o5a6b7c8d9e0"
down_revision = "n4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime
    op.create_table(
        "community_brief",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("community_id", sa.Uuid(), nullable=False),
        sa.Column("goal", sa.Text(), nullable=False, server_default=""),
        sa.Column("roles_needed", sa.Text(), nullable=False, server_default=""),
        sa.Column("requirements", sa.Text(), nullable=False, server_default=""),
        sa.Column("progress", sa.Text(), nullable=False, server_default=""),
        sa.Column("links", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=True),
        sa.Column("created_at", stamp(), nullable=False),
        sa.Column("updated_at", stamp(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["community_id"], ["community.id"]),
        sa.ForeignKeyConstraint(["updated_by"], ["user.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_community_brief_community_id",
        "community_brief",
        ["community_id"],
        unique=True,
    )
    with op.batch_alter_table("community_message") as batch:
        batch.add_column(
            sa.Column(
                "kind",
                sqlmodel.sql.sqltypes.AutoString(length=32),
                nullable=False,
                server_default="USER",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("community_message") as batch:
        batch.drop_column("kind")
    op.drop_index("ix_community_brief_community_id", table_name="community_brief")
    op.drop_table("community_brief")
