"""index local keyword search without introducing a search service

Revision ID: u80ae7f80911
Revises: t79fd6e7f800
"""

from collections.abc import Sequence

from alembic import op

revision = "u80ae7f80911"
down_revision = "t79fd6e7f800"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for table, column, index in (
        ("content_post", "body", "ix_content_post_body_trgm"),
        ("community_message", "content", "ix_community_message_content_trgm"),
        ("direct_message", "content", "ix_direct_message_content_trgm"),
        ("media_object", "filename", "ix_media_object_filename_trgm"),
    ):
        op.create_index(index, table, [column], postgresql_using="gin",
                        postgresql_ops={column: "gin_trgm_ops"})


def downgrade() -> None:
    for table, index in (
        ("media_object", "ix_media_object_filename_trgm"),
        ("direct_message", "ix_direct_message_content_trgm"),
        ("community_message", "ix_community_message_content_trgm"),
        ("content_post", "ix_content_post_body_trgm"),
    ):
        op.drop_index(index, table_name=table)
