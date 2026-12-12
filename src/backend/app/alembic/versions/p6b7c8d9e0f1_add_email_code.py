"""email verification codes for sign-up and password reset

Revision ID: p6b7c8d9e0f1
Revises: o5a6b7c8d9e0
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "p6b7c8d9e0f1"
down_revision = "o5a6b7c8d9e0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    stamp = sqlmodel.sql.sqltypes.UTCDateTime()
    op.create_table(
        "email_code",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("purpose", sa.String(16), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("created_at", stamp, nullable=False),
        sa.Column("expires_at", stamp, nullable=False),
        sa.Column("consumed_at", stamp, nullable=True),
    )
    op.create_index("ix_email_code_email_purpose", "email_code", ["email", "purpose"])
    op.create_index("ix_email_code_created_at", "email_code", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_email_code_created_at", table_name="email_code")
    op.drop_index("ix_email_code_email_purpose", table_name="email_code")
    op.drop_table("email_code")
