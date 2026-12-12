"""GET /communities computes per-community fields in batch queries: same values
as the per-community path (community_public), constant query count."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session

from app.agent.models import UserBlock, utc_now
from app.api.routes.communities import community_public
from app.community.models import Community, CommunityMemberSetting, CommunityMembership
from app.community.service import list_communities
from app.core.db import engine
from app.messaging.models import CommunityMessage, CommunityRoom, MessageReadCursor
from tests.community.test_communities import authenticated_user


@contextmanager
def count_queries() -> Iterator[list[str]]:
    statements: list[str] = []

    def record(*args: object) -> None:
        statements.append(
            str(args[2])
        )  # (conn, cursor, statement, parameters, context, executemany)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def add_message(
    db: Session, room: CommunityRoom, sender_id: uuid.UUID, **extra: object
) -> None:
    room.next_message_seq += 1
    db.add(room)
    db.add(
        CommunityMessage(
            room_id=room.id,
            community_id=room.community_id,
            sender_id=sender_id,
            seq=room.next_message_seq,
            client_message_id=uuid.uuid4(),
            payload_hash=uuid.uuid4().hex,
            content="消息",
            **extra,
        )
    )


def build_communities(
    db: Session, me: uuid.UUID, others: list[uuid.UUID], n: int
) -> None:
    """n communities with varied state: roles, settings, read cursors, blocked
    senders, deleted/hidden messages, archived rooms, late joins without history,
    an archived community and one I left."""
    friend, blocked, stranger = others
    db.add(UserBlock(blocker_id=me, blocked_id=blocked))
    now = utc_now()
    for i in range(n):
        community = Community(
            slug=f"batch-{uuid.uuid4().hex[:12]}",
            name=f"群{i}",
            owner_id=friend if i % 3 else me,
            invite_policy="ALL" if i % 4 == 1 else "ADMINS",
            history_visible_to_new_members=i % 3 != 2,
            status="ARCHIVED" if i == 6 else "ACTIVE",
            created_at=now - timedelta(minutes=i),
        )
        db.add(community)
        db.flush()
        role = "OWNER" if i % 3 == 0 else ("MODERATOR" if i % 3 == 1 else "MEMBER")
        db.add(
            CommunityMembership(
                community_id=community.id,
                user_id=me,
                role=role,
                status="LEFT" if i == 7 else "ACTIVE",
                joined_at=now - timedelta(minutes=30)
                if i % 3 == 2
                else now - timedelta(days=1),
            )
        )
        for other in (friend, blocked, stranger)[: 1 + i % 3]:
            db.add(
                CommunityMembership(
                    community_id=community.id,
                    user_id=other,
                    role="OWNER" if other == friend and i % 3 else "MEMBER",
                )
            )
        if i % 2:
            db.add(
                CommunityMemberSetting(
                    community_id=community.id,
                    user_id=me,
                    alias=f"别名{i}",
                    pinned=i % 4 == 1,
                    mute_mode="SILENT" if i % 4 == 3 else "IMPORTANT",
                    hidden=i == 5,
                )
            )
        if i == 0:
            continue  # a community with no rooms at all
        rooms = [
            CommunityRoom(
                community_id=community.id, name=f"房间{i}-{k}", created_by=friend
            )
            for k in range(2)
        ]
        if i % 2 == 0:
            rooms[1].status = "ARCHIVED"
        for room in rooms:
            db.add(room)
        db.flush()
        for k in range(i + 1):
            add_message(
                db,
                rooms[k % 2],
                friend,
                created_at=now - timedelta(hours=1) if k == 0 else now,
            )
        add_message(db, rooms[0], me)
        add_message(db, rooms[0], blocked)
        add_message(db, rooms[0], stranger, deleted_at=now)
        add_message(db, rooms[1], stranger, moderation_status="HIDDEN")
        if i % 2:
            db.add(MessageReadCursor(room_id=rooms[0].id, user_id=me, last_read_seq=2))
    db.commit()


def old_list(
    db: Session, user_id: uuid.UUID, include_archived: bool
) -> list[dict[str, object]]:
    db.expire_all()
    return [
        community_public(db, community, user_id).model_dump(mode="json")
        for community in list_communities(
            db, user_id=user_id, include_archived=include_archived
        )
    ]


def test_batched_list_matches_per_community_path(
    client: TestClient, db: Session
) -> None:
    me, headers = authenticated_user(client, db)
    others = [authenticated_user(client, db)[0].id for _ in range(3)]
    build_communities(db, me.id, others, 8)
    for include_archived in (False, True):
        response = client.get(
            "/api/v1/communities",
            headers=headers,
            params={"include_archived": include_archived},
        )
        assert response.status_code == 200, response.text
        expected = old_list(db, me.id, include_archived)
        assert len(expected) == (7 if include_archived else 6)
        assert response.json() == expected
        # The fixture really varies what the batch computes.
        assert len({item["my_unread_count"] for item in expected}) > 2
        assert len({item["member_count"] for item in expected}) == 3
        assert {item["my_role"] for item in expected} == {
            "OWNER",
            "MODERATOR",
            "MEMBER",
        }


def test_list_query_count_does_not_grow_with_communities(
    client: TestClient, db: Session
) -> None:
    counts = []
    for n in (2, 8):
        me, headers = authenticated_user(client, db)
        others = [authenticated_user(client, db)[0].id for _ in range(3)]
        build_communities(db, me.id, others, n)
        with count_queries() as statements:
            response = client.get("/api/v1/communities", headers=headers)
        assert response.status_code == 200
        counts.append(len(statements))
    assert counts[0] == counts[1], counts
    assert counts[1] <= 12, counts
