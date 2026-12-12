"""align community schema with SQLModel metadata

Revision ID: b72a901d4e31
Revises: b71f6b3a2c10
"""

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision = "b72a901d4e31"
down_revision = "b71f6b3a2c10"
branch_labels = None
depends_on = None

_TIMESTAMP_COLUMNS = {
    "community": ("created_at", "updated_at"),
    "community_invite": ("expires_at", "created_at", "revoked_at"),
    "community_invite_redemption": ("redeemed_at",),
    "community_membership": (
        "joined_at",
        "left_at",
        "banned_at",
        "created_at",
        "updated_at",
    ),
}


def upgrade() -> None:
    for table_name, column_names in _TIMESTAMP_COLUMNS.items():
        for column_name in column_names:
            op.alter_column(
                table_name,
                column_name,
                existing_type=sa.DateTime(),
                type_=sqlmodel.sql.sqltypes.UTCDateTime(),
                postgresql_using=f"{column_name} AT TIME ZONE 'UTC'",
            )
    op.drop_constraint("community_slug_key", "community", type_="unique")
    op.drop_constraint(
        "community_invite_token_hash_key", "community_invite", type_="unique"
    )


def downgrade() -> None:
    op.create_unique_constraint("community_slug_key", "community", ["slug"])
    op.create_unique_constraint(
        "community_invite_token_hash_key", "community_invite", ["token_hash"]
    )
    for table_name, column_names in _TIMESTAMP_COLUMNS.items():
        for column_name in column_names:
            op.alter_column(
                table_name,
                column_name,
                existing_type=sqlmodel.sql.sqltypes.UTCDateTime(),
                type_=sa.DateTime(),
                postgresql_using=f"{column_name} AT TIME ZONE 'UTC'",
            )
