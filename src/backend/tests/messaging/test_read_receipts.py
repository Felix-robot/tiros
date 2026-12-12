import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlmodel import Session

from app.core.db import engine
from app.messaging import receipts
from tests.community.test_communities import (
    authenticated_user,
    create_community,
    current_code,
    join_code,
)

API = "/api/v1"


def _dm_pair(
    client: TestClient, db: Session
) -> tuple[dict[str, str], dict[str, str], str]:
    _, a = authenticated_user(client, db)
    _, b = authenticated_user(client, db)
    handle = "rcpt" + uuid.uuid4().hex[:12]
    assert (
        client.put(
            f"{API}/profiles/me/public",
            headers=b,
            json={
                "handle": handle,
                "display_name": "B",
                "visibility": "PUBLIC",
            },
        ).status_code
        == 200
    )
    rel = client.post(
        f"{API}/contacts/requests", headers=a, json={"handle": handle}
    ).json()
    accepted = client.post(
        f"{API}/contacts/{rel['id']}:accept", headers={**b, "If-Match": "1"}
    )
    assert accepted.status_code == 200, accepted.text
    return a, b, accepted.json()["conversation_id"]


def _send_dm(
    client: TestClient, h: dict[str, str], cid: str, text: str
) -> dict[str, object]:
    r = client.post(
        f"{API}/conversations/{cid}/messages",
        headers=h,
        json={"content": text, "client_message_id": str(uuid.uuid4())},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _set_receipts(client: TestClient, h: dict[str, str], on: bool) -> None:
    cur = client.get(f"{API}/privacy/me", headers=h).json()
    assert cur["read_receipts"] in (True, False)
    r = client.put(
        f"{API}/privacy/me",
        headers={**h, "If-Match": str(cur["version"])},
        json={
            "tiros_recommendable": cur["tiros_recommendable"],
            "invitation_scope": cur["invitation_scope"],
            "read_receipts": on,
        },
    )
    assert r.status_code == 200 and r.json()["read_receipts"] is on, r.text


@pytest.mark.usefixtures("v6_features")
def test_dm_receipt_flips_after_peer_reads(client: TestClient, db: Session) -> None:
    a, b, cid = _dm_pair(client, db)
    sent = _send_dm(client, a, cid, "hi")
    assert sent["read_by_peer"] is False
    url = f"{API}/conversations/{cid}/messages"
    mine = client.get(url, headers=a).json()
    assert mine[0]["read_by_peer"] is False
    # the peer never sees receipts on messages that aren't theirs
    assert client.get(url, headers=b).json()[0]["read_by_peer"] is None
    assert (
        client.post(
            f"{API}/conversations/{cid}/read-cursor",
            headers=b,
            json={"last_read_seq": sent["seq"]},
        ).status_code
        == 200
    )
    assert client.get(url, headers=a).json()[0]["read_by_peer"] is True
    second = _send_dm(client, a, cid, "again")
    by_id = {m["id"]: m["read_by_peer"] for m in client.get(url, headers=a).json()}
    assert by_id == {sent["id"]: True, second["id"]: False}


@pytest.mark.usefixtures("v6_features")
@pytest.mark.parametrize("who_turns_off", ["sender", "reader"])
def test_dm_receipts_are_reciprocal(
    client: TestClient, db: Session, who_turns_off: str
) -> None:
    a, b, cid = _dm_pair(client, db)
    sent = _send_dm(client, a, cid, "hi")
    client.post(
        f"{API}/conversations/{cid}/read-cursor",
        headers=b,
        json={"last_read_seq": sent["seq"]},
    )
    _set_receipts(client, a if who_turns_off == "sender" else b, False)
    url = f"{API}/conversations/{cid}/messages"
    assert [m["read_by_peer"] for m in client.get(url, headers=a).json()] == [None]
    # and the other direction is hidden too
    reply = _send_dm(client, b, cid, "yo")
    assert reply["read_by_peer"] is None
    client.post(
        f"{API}/conversations/{cid}/read-cursor",
        headers=a,
        json={"last_read_seq": reply["seq"]},
    )
    assert [m["read_by_peer"] for m in client.get(url, headers=b).json()] == [
        None,
        None,
    ]
    _set_receipts(client, a if who_turns_off == "sender" else b, True)
    assert client.get(url, headers=a).json()[0]["read_by_peer"] is True


def _group(client: TestClient, db: Session, n_members: int):  # type: ignore[no-untyped-def]
    owner_user, owner = authenticated_user(client, db)
    community = create_community(client, owner)
    cid = str(community["id"])
    code = str(current_code(client, owner, cid)["token"])
    members = []
    for i in range(n_members):
        user, h = authenticated_user(client, db)
        assert (
            join_code(
                client, h, code, key=f"rcpt-{uuid.uuid4().hex[:6]}-{i}"
            ).status_code
            == 200
        )
        members.append((user, h))
    room = client.get(f"{API}/communities/{cid}/rooms", headers=owner).json()[0]["id"]
    return owner_user, owner, members, room


def _post(
    client: TestClient, h: dict[str, str], room: str, text: str
) -> dict[str, object]:
    r = client.post(
        f"{API}/rooms/{room}/messages",
        headers=h,
        json={"content": text, "client_message_id": str(uuid.uuid4())},
    )
    assert r.status_code == 201, r.text
    return r.json()


def _read(client: TestClient, h: dict[str, str], room: str, seq: object) -> None:
    assert (
        client.post(
            f"{API}/rooms/{room}/read-cursor", headers=h, json={"last_read_seq": seq}
        ).status_code
        == 200
    )


def test_group_counts_lists_privacy_and_blocks(client: TestClient, db: Session) -> None:
    _, owner, members, room = _group(client, db, 4)
    (u1, h1), (u2, h2), (u3, h3), (u4, h4) = members
    first = _post(client, owner, room, "第一条")
    second = _post(client, owner, room, "第二条")
    _read(client, h1, room, second["seq"])
    _read(client, h2, room, first["seq"])
    counts = {
        i["message_id"]: (i["read_count"], i["total"])
        for i in client.get(f"{API}/rooms/{room}/receipts", headers=owner).json()[
            "items"
        ]
    }
    assert counts == {first["id"]: (2, 4), second["id"]: (1, 4)}
    # someone else's message isn't yours to inspect; non-members get 404
    other = _post(client, h1, room, "成员的消息")
    assert (
        client.get(
            f"{API}/rooms/{room}/messages/{other['id']}/receipts", headers=owner
        ).status_code
        == 404
    )
    _, outsider = authenticated_user(client, db)
    assert (
        client.get(f"{API}/rooms/{room}/receipts", headers=outsider).status_code == 404
    )

    sheet = client.get(
        f"{API}/rooms/{room}/messages/{second['id']}/receipts", headers=owner
    ).json()
    assert sheet["read_count"] == 1 and sheet["total"] == 4 and not sheet["count_only"]
    assert [p["user_id"] for p in sheet["read"]] == [str(u1.id)]
    assert {p["user_id"] for p in sheet["unread"]} == {
        str(u2.id),
        str(u3.id),
        str(u4.id),
    }
    assert all(p["name"] for p in sheet["read"] + sheet["unread"])

    # a member with receipts off is neither counted nor listed
    _set_receipts(client, h1, False)
    # blocked people (either way) are left out too
    assert (
        client.post(
            f"{API}/blocks", headers=h4, json={"user_id": str(_uid(client, owner))}
        ).status_code
        == 204
    )
    sheet = client.get(
        f"{API}/rooms/{room}/messages/{second['id']}/receipts", headers=owner
    ).json()
    assert (sheet["read_count"], sheet["total"]) == (0, 2)
    assert {p["user_id"] for p in sheet["unread"]} == {str(u2.id), str(u3.id)}
    # reciprocal: with my own receipts off I see none
    _set_receipts(client, owner, False)
    assert (
        client.get(f"{API}/rooms/{room}/receipts", headers=owner).json()["items"] == []
    )
    off = client.get(
        f"{API}/rooms/{room}/messages/{second['id']}/receipts", headers=owner
    ).json()
    assert off["read"] == [] and off["unread"] == [] and off["total"] == 0
    del h3


def _uid(client: TestClient, h: dict[str, str]) -> str:
    return str(client.get(f"{API}/users/me", headers=h).json()["id"])


def test_group_large_count_only_and_batched(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(receipts, "GROUP_LIST_MAX", 2)
    _, owner, members, room = _group(client, db, 3)
    sent = [_post(client, owner, room, f"消息{i}") for i in range(6)]
    for _, h in members:
        _read(client, h, room, sent[2]["seq"])
    sheet = client.get(
        f"{API}/rooms/{room}/messages/{sent[0]['id']}/receipts", headers=owner
    ).json()
    assert (
        sheet["count_only"]
        and sheet["read"] == []
        and (sheet["read_count"], sheet["total"]) == (3, 3)
    )

    statements: list[str] = []

    def count(*args: object) -> None:
        statements.append(str(args[2]))

    event.listen(engine, "before_cursor_execute", count)
    try:
        items = client.get(f"{API}/rooms/{room}/receipts", headers=owner).json()[
            "items"
        ]
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert {i["message_id"]: i["read_count"] for i in items} == {
        m["id"]: (3 if i <= 2 else 0) for i, m in enumerate(sent)
    }
    # the counts don't grow with messages or members: a fixed handful of queries
    receipt_queries = [
        s
        for s in statements
        if "message_read_cursor" in s or "community_membership" in s
    ]
    assert len(receipt_queries) <= 5, statements
