"""contacts → follows (12-12 CTO: 互相关注和加联系人等价)

Every ACCEPTED contact pair follows each other (both directions); every
PENDING contact request becomes a follow from the requester to the target.
Existing follows are kept, blocked pairs are skipped. The contact tables stay
(DM conversations hang off them). No outbox events: nobody gets a
「X 关注了你」 for a relation they already had.

Revision ID: fol2c0a1b2c3
Revises: rcpt1a2b3c4d
"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "fol2c0a1b2c3"
down_revision = "rcpt1a2b3c4d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

contact = sa.table(
    "contact_relation",
    sa.column("requester_id", sa.Uuid()),
    sa.column("recipient_id", sa.Uuid()),
    sa.column("status", sa.String()),
    sa.column("updated_at", sa.DateTime()),
)
follow = sa.table(
    "user_follow",
    sa.column("id", sa.Uuid()),
    sa.column("follower_id", sa.Uuid()),
    sa.column("followee_id", sa.Uuid()),
    sa.column("created_at", sa.DateTime()),
)
block = sa.table(
    "user_block",
    sa.column("blocker_id", sa.Uuid()),
    sa.column("blocked_id", sa.Uuid()),
)


def upgrade() -> None:
    bind = op.get_bind()
    blocked = {
        frozenset((a, b))
        for a, b in bind.execute(sa.select(block.c.blocker_id, block.c.blocked_id))
    }
    existing = {
        (a, b)
        for a, b in bind.execute(sa.select(follow.c.follower_id, follow.c.followee_id))
    }
    wanted: dict[tuple[uuid.UUID, uuid.UUID], datetime] = {}
    rows = bind.execute(
        sa.select(
            contact.c.requester_id,
            contact.c.recipient_id,
            contact.c.status,
            contact.c.updated_at,
        ).where(contact.c.status.in_(("ACCEPTED", "PENDING")))
    )
    for requester, recipient, status, at in rows:
        if requester == recipient or frozenset((requester, recipient)) in blocked:
            continue
        pairs = [(requester, recipient)]
        if status == "ACCEPTED":
            pairs.append((recipient, requester))
        for pair in pairs:
            if pair not in existing:
                wanted.setdefault(pair, at or datetime.now(UTC))
    if wanted:
        op.bulk_insert(
            follow,
            [
                {"id": uuid.uuid4(), "follower_id": a, "followee_id": b, "created_at": at}
                for (a, b), at in wanted.items()
            ],
        )


def downgrade() -> None:
    # The follows cannot be told apart from ones people made themselves; keep them.
    pass
