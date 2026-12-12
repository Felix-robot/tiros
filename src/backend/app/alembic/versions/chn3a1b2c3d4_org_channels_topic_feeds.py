"""频道改版（12-12 CTO）

- 社群频道：content_channel 加 community_id（一个社群一个）、created_by、pinned_post_id。
- 官方频道按主题自动收录：content_post_channel_tag，并给已有帖子补标记。
- 「仅联系人可见」和「仅互关好友」合并成「互相关注可见」：CONTACTS → MUTUAL。

Revision ID: chn3a1b2c3d4
Revises: fol2c0a1b2c3
"""

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision = "chn3a1b2c3d4"
down_revision = "fol2c0a1b2c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("content_channel") as batch:
        batch.add_column(sa.Column("community_id", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("created_by", sa.Uuid(), nullable=True))
        batch.add_column(sa.Column("pinned_post_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key(
            "fk_content_channel_community", "community", ["community_id"], ["id"]
        )
        batch.create_foreign_key(
            "fk_content_channel_created_by", "user", ["created_by"], ["id"]
        )
    op.create_index(
        "ix_content_channel_community_id",
        "content_channel",
        ["community_id"],
        unique=True,
    )
    op.create_table(
        "content_post_channel_tag",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "post_id", sa.Uuid(), sa.ForeignKey("content_post.id"), nullable=False
        ),
        sa.Column(
            "channel_id", sa.Uuid(), sa.ForeignKey("content_channel.id"), nullable=False
        ),
        sa.UniqueConstraint("post_id", "channel_id"),
    )
    op.create_index(
        "ix_content_post_channel_tag_post_id", "content_post_channel_tag", ["post_id"]
    )
    op.create_index(
        "ix_content_post_channel_tag_channel_id",
        "content_post_channel_tag",
        ["channel_id"],
    )
    op.execute(
        "UPDATE content_post SET visibility = 'MUTUAL' WHERE visibility = 'CONTACTS'"
    )

    # 已有帖子按同一套关键词补标记（最近 20000 条）
    from app.content.channel_topics import classify

    bind = op.get_bind()
    channels = dict(
        bind.execute(
            sa.text(
                "SELECT slug, id FROM content_channel WHERE community_id IS NULL AND status = 'ACTIVE'"
            )
        ).all()
    )
    if not channels:
        return
    posts = bind.execute(
        sa.text(
            "SELECT id, body FROM content_post WHERE status = 'PUBLISHED' ORDER BY created_at DESC LIMIT 20000"
        )
    ).all()
    tag = sa.table(
        "content_post_channel_tag",
        sa.column("id", sa.Uuid()),
        sa.column("post_id", sa.Uuid()),
        sa.column("channel_id", sa.Uuid()),
    )
    rows = []
    for post_id, body in posts:
        for slug in classify(body or ""):
            if slug in channels:
                pid = (
                    post_id
                    if isinstance(post_id, uuid.UUID)
                    else uuid.UUID(str(post_id))
                )
                cid = channels[slug]
                cid = cid if isinstance(cid, uuid.UUID) else uuid.UUID(str(cid))
                rows.append({"id": uuid.uuid4(), "post_id": pid, "channel_id": cid})
    if rows:
        op.bulk_insert(tag, rows)


def downgrade() -> None:
    op.drop_index(
        "ix_content_post_channel_tag_channel_id", table_name="content_post_channel_tag"
    )
    op.drop_index(
        "ix_content_post_channel_tag_post_id", table_name="content_post_channel_tag"
    )
    op.drop_table("content_post_channel_tag")
    op.drop_index("ix_content_channel_community_id", table_name="content_channel")
    with op.batch_alter_table("content_channel") as batch:
        batch.drop_constraint("fk_content_channel_created_by", type_="foreignkey")
        batch.drop_constraint("fk_content_channel_community", type_="foreignkey")
        batch.drop_column("pinned_post_id")
        batch.drop_column("created_by")
        batch.drop_column("community_id")
