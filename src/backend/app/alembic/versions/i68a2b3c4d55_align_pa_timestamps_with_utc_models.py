"""align PA sharing timestamps with UTC-aware models

Revision ID: i68a2b3c4d55
Revises: h57f1a2b3c44
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "i68a2b3c4d55"
down_revision = "h57f1a2b3c44"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    utc_type = sqlmodel.sql.sqltypes.UTCDateTime()
    op.alter_column(
        "connection_message",
        "created_at",
        existing_type=sa.DateTime(),
        type_=utc_type,
        existing_nullable=False,
        postgresql_using="created_at AT TIME ZONE 'UTC'",
    )
    op.alter_column(
        "pa_share",
        "window_started_at",
        existing_type=sa.DateTime(),
        type_=utc_type,
        existing_nullable=False,
        postgresql_using="window_started_at AT TIME ZONE 'UTC'",
    )


def downgrade() -> None:
    utc_type = sqlmodel.sql.sqltypes.UTCDateTime()
    op.alter_column(
        "pa_share",
        "window_started_at",
        existing_type=utc_type,
        type_=sa.DateTime(),
        existing_nullable=False,
        postgresql_using="window_started_at AT TIME ZONE 'UTC'",
    )
    op.alter_column(
        "connection_message",
        "created_at",
        existing_type=utc_type,
        type_=sa.DateTime(),
        existing_nullable=False,
        postgresql_using="created_at AT TIME ZONE 'UTC'",
    )
