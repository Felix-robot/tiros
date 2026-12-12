"""产品文档包 4.3 邀请码与二维码入群 — acceptance scenarios."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlmodel import Session, select

from app.community.invite_codes import CODE_ALPHABET, normalize_code
from app.community.models import (
    Community,
    CommunityInvite,
    CommunityMembership,
    utc_now,
)
from app.core.config import settings
from app.messaging.models import CommunityRoom
from tests.community.test_communities import authenticated_user, create_community
from tests.tiros.helpers import make_connection

API = settings.API_V1_STR


def code_of(client: TestClient, headers: dict[str, str], community_id: str) -> Any:
    response = client.get(
        f"{API}/communities/{community_id}/invite-code", headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()


def join(
    client: TestClient,
    headers: dict[str, str],
    code: str,
    *,
    key: str | None = None,
    device: str | None = None,
) -> Response:
    extra = {"X-Device-Id": device} if device else {}
    return client.post(
        f"{API}/invite-codes/{code}:join",
        headers={**headers, "Idempotency-Key": key or uuid.uuid4().hex, **extra},
    )


def problem(response: Response) -> tuple[str, str]:
    body = response.json()
    return body["code"], body["detail"]


def new_member(client: TestClient, db: Session, code: str) -> dict[str, str]:
    _, headers = authenticated_user(client, db)
    response = join(client, headers, code)
    assert response.status_code == 200, response.text
    return headers


def test_code_format_member_view_and_default_room(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    community_id = str(community["id"])
    assert community["max_members"] == 200

    current = code_of(client, owner_headers, community_id)
    assert len(current["code"]) == 6
    assert set(current["code"]) <= set(CODE_ALPHABET)
    assert not set(current["code"]) & set("01OI")
    assert current["used_count"] == 0
    assert current["max_uses"] == settings.INVITE_CODE_MAX_USES
    assert current["can_revoke"] is True
    assert current["join_url"].endswith(f"/join/{current['code']}")
    # Same code on every read: exactly one current code per community.
    assert code_of(client, owner_headers, community_id)["code"] == current["code"]

    rooms = db.exec(
        select(CommunityRoom).where(
            CommunityRoom.community_id == uuid.UUID(community_id)
        )
    ).all()
    assert [room.room_type for room in rooms] == ["GENERAL"]

    _, outsider_headers = authenticated_user(client, db)
    assert (
        client.get(
            f"{API}/communities/{community_id}/invite-code", headers=outsider_headers
        ).status_code
        == 404
    )

    member_headers = new_member(client, db, current["code"])
    member_view = code_of(client, member_headers, community_id)
    assert member_view["code"] == current["code"]
    assert member_view["used_count"] == 1
    assert member_view["can_revoke"] is False


def test_preview_join_success_and_already_member(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    owner.full_name = "群主小王"
    db.add(owner)
    db.commit()
    community = create_community(client, owner_headers)
    community_id = str(community["id"])
    code = code_of(client, owner_headers, community_id)["code"]

    _, member_headers = authenticated_user(client, db)
    anonymous = client.get(f"{API}/invite-codes/{code}/preview")
    assert anonymous.status_code == 401
    preview = client.get(
        f"{API}/invite-codes/{code.lower()}/preview", headers=member_headers
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["community_name"] == "AI Native Builders"
    assert body["owner_name"] == "群主小王"
    assert body["member_count"] == 1
    assert body["community_description"] == "Find trusted collaborators"

    # Lower case and separators are accepted for the same code.
    spaced = f"{code[:3].lower()} {code[3:].lower()}"
    first = join(client, member_headers, spaced, key="join-once")
    assert first.status_code == 200, first.text
    result = first.json()
    assert result["status"] == "JOINED"
    assert result["message"] == "你已成功加入「AI Native Builders」群聊"
    room = db.get(CommunityRoom, uuid.UUID(result["room_id"]))
    assert room is not None and str(room.community_id) == community_id
    assert result["contact_names"] == [] and result["contact_total"] == 0

    replay = join(client, member_headers, code, key="join-once")
    assert replay.status_code == 200
    assert replay.json()["membership"]["id"] == result["membership"]["id"]

    again = join(client, member_headers, code)
    assert again.status_code == 200
    assert again.json()["status"] == "ALREADY_MEMBER"
    assert again.json()["message"] == "你已在该群聊中"
    assert again.json()["room_id"] == result["room_id"]
    assert code_of(client, owner_headers, community_id)["used_count"] == 1


def test_tenth_join_rotates_code_and_old_code_is_unavailable(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "INVITE_CODE_MAX_USES", 10)
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    first_code = code_of(client, owner_headers, community_id)["code"]
    for _ in range(10):
        new_member(client, db, first_code)

    current = code_of(client, owner_headers, community_id)
    assert current["code"] != first_code
    assert current["used_count"] == 0

    _, late_headers = authenticated_user(client, db)
    late = join(client, late_headers, first_code)
    assert late.status_code == 404
    assert problem(late) == ("INVITE_UNAVAILABLE", "邀请码不可用")
    history = client.get(
        f"{API}/communities/{community_id}/invite-codes", headers=owner_headers
    )
    assert history.status_code == 200
    statuses = {item["code"]: item["status"] for item in history.json()}
    assert statuses[first_code] == "EXHAUSTED"
    assert statuses[current["code"]] == "ACTIVE"
    assert join(client, late_headers, current["code"]).status_code == 200


def test_revoke_is_admin_only_and_issues_new_code(
    client: TestClient, db: Session
) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    old_code = code_of(client, owner_headers, community_id)["code"]
    member_headers = new_member(client, db, old_code)

    denied = client.post(
        f"{API}/communities/{community_id}/invite-code:revoke", headers=member_headers
    )
    assert denied.status_code == 404
    member_history = client.get(
        f"{API}/communities/{community_id}/invite-codes", headers=member_headers
    )
    assert member_history.status_code == 404

    revoked = client.post(
        f"{API}/communities/{community_id}/invite-code:revoke", headers=owner_headers
    )
    assert revoked.status_code == 200, revoked.text
    new_code = revoked.json()["code"]
    assert new_code != old_code
    assert code_of(client, member_headers, community_id)["code"] == new_code

    _, joiner_headers = authenticated_user(client, db)
    stale = join(client, joiner_headers, old_code)
    assert stale.status_code == 404
    assert stale.json()["detail"] == "邀请码不可用"
    preview = client.get(
        f"{API}/invite-codes/{old_code}/preview", headers=joiner_headers
    )
    assert preview.status_code == 404
    history = client.get(
        f"{API}/communities/{community_id}/invite-codes", headers=owner_headers
    ).json()
    assert {item["code"]: item["status"] for item in history}[old_code] == "REVOKED"


def test_moderator_can_revoke(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    code = code_of(client, owner_headers, community_id)["code"]
    moderator, moderator_headers = authenticated_user(client, db)
    assert join(client, moderator_headers, code).status_code == 200
    membership = db.exec(
        select(CommunityMembership).where(
            CommunityMembership.user_id == moderator.id,
            CommunityMembership.community_id == uuid.UUID(community_id),
        )
    ).one()
    membership.role = "MODERATOR"
    db.add(membership)
    db.commit()
    assert code_of(client, moderator_headers, community_id)["can_revoke"] is True
    response = client.post(
        f"{API}/communities/{community_id}/invite-code:revoke",
        headers=moderator_headers,
    )
    assert response.status_code == 200


def test_expired_code_rotates_lazily(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    old_code = code_of(client, owner_headers, community_id)["code"]
    invite = db.exec(
        select(CommunityInvite).where(CommunityInvite.code == old_code)
    ).one()
    invite.expires_at = utc_now() - timedelta(minutes=1)
    db.add(invite)
    db.commit()

    _, joiner_headers = authenticated_user(client, db)
    expired = join(client, joiner_headers, old_code)
    assert expired.status_code == 404
    assert expired.json()["code"] == "INVITE_UNAVAILABLE"
    db.expire_all()
    current = code_of(client, owner_headers, community_id)
    assert current["code"] != old_code
    history = client.get(
        f"{API}/communities/{community_id}/invite-codes", headers=owner_headers
    ).json()
    assert {item["code"]: item["status"] for item in history}[old_code] == "EXPIRED"
    assert sum(1 for item in history if item["status"] == "ACTIVE") == 1, (
        "exactly one active code"
    )


def test_banned_user_gets_uniform_error_and_left_user_can_rejoin(
    client: TestClient, db: Session
) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    code = code_of(client, owner_headers, community_id)["code"]
    banned, banned_headers = authenticated_user(client, db)
    leaver, leaver_headers = authenticated_user(client, db)
    assert join(client, banned_headers, code).status_code == 200
    assert join(client, leaver_headers, code).status_code == 200

    ban = client.post(
        f"{API}/communities/{community_id}/members/{banned.id}:ban",
        headers=owner_headers,
    )
    assert ban.status_code == 200, ban.text
    blocked = join(client, banned_headers, code)
    assert blocked.status_code == 404
    assert problem(blocked) == ("INVITE_UNAVAILABLE", "邀请码不可用")

    leave = client.post(
        f"{API}/communities/{community_id}/members/me:leave", headers=leaver_headers
    )
    assert leave.status_code == 200, leave.text
    rejoin = join(client, leaver_headers, code)
    assert rejoin.status_code == 200, rejoin.text
    assert rejoin.json()["status"] == "JOINED"
    # Leaving and rejoining with the same code does not burn another place.
    assert code_of(client, owner_headers, community_id)["used_count"] == 2


def test_format_errors_and_throttling(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    real_code = code_of(client, owner_headers, community_id)["code"]
    _, guesser_headers = authenticated_user(client, db)

    short = join(client, guesser_headers, "ABC")
    assert short.status_code == 422
    assert problem(short) == ("INVITE_CODE_FORMAT", "请输入 6 位邀请码")
    assert normalize_code("ab0cd1") is None  # 0/1 are not in the alphabet
    for index in range(9):
        wrong = join(client, guesser_headers, f"ZZZZZ{CODE_ALPHABET[index]}")
        assert wrong.status_code == 404
    throttled = join(client, guesser_headers, real_code)
    assert throttled.status_code == 429
    assert throttled.json()["detail"] == "尝试次数过多，请稍后再试"

    # Another account on the same device is throttled by the device id too.
    _, device_a = authenticated_user(client, db)
    for index in range(10):
        join(client, device_a, f"YYYYY{CODE_ALPHABET[index]}", device="phone-1")
    _, device_b = authenticated_user(client, db)
    assert join(client, device_b, real_code, device="phone-1").status_code == 429
    assert join(client, device_b, real_code, device="phone-2").status_code == 200


def test_member_cap(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    code = code_of(client, owner_headers, community_id)["code"]
    community = db.get(Community, uuid.UUID(community_id))
    assert community is not None
    community.max_members = 2
    db.add(community)
    db.commit()
    new_member(client, db, code)
    _, full_headers = authenticated_user(client, db)
    full = join(client, full_headers, code)
    assert full.status_code == 409
    assert problem(full) == ("COMMUNITY_FULL", "该群聊人数已满")
    assert code_of(client, owner_headers, community_id)["used_count"] == 1


def test_join_lists_contacts_in_group(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    code = code_of(client, owner_headers, community_id)["code"]
    joiner, joiner_headers = authenticated_user(client, db)
    friends = []
    for index in range(3):
        friend, friend_headers = authenticated_user(client, db)
        friend.full_name = f"联系人{index}"
        db.add(friend)
        assert join(client, friend_headers, code).status_code == 200
        friends.append(friend)
    stranger, stranger_headers = authenticated_user(client, db)
    assert join(client, stranger_headers, code).status_code == 200
    for index, friend in enumerate(friends[:2]):
        make_connection(
            db,
            joiner.id if index == 0 else friend.id,
            friend.id if index == 0 else joiner.id,
        )
    make_connection(db, joiner.id, friends[2].id, status="PENDING")
    db.commit()
    result = join(client, joiner_headers, code).json()
    assert result["contact_names"] == ["联系人0", "联系人1"]
    assert result["message"].endswith("群聊，此群还有：联系人0、联系人1 等 2 人")
    assert result["contact_total"] == 2


def test_legacy_long_links_are_retired(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the switch off, only 6-digit codes work (what the PRD asks for)."""

    monkeypatch.setattr(settings, "LEGACY_INVITE_TOKENS_ENABLED", False)
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    created = client.post(
        f"{API}/communities/{community_id}/invites",
        headers=owner_headers,
        json={
            "max_uses": 100,
            "expires_at": (utc_now() + timedelta(days=30)).isoformat(),
        },
    )
    assert created.status_code == 410
    code = code_of(client, owner_headers, community_id)["code"]
    _, member_headers = authenticated_user(client, db)
    # A code is not accepted on the legacy redeem route either.
    legacy = client.post(
        f"{API}/community-invites/{code}:redeem",
        headers={**member_headers, "Idempotency-Key": "legacy"},
    )
    assert legacy.status_code == 404


def test_client_fingerprint_ignores_proxy_and_spoofed_hops(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from starlette.requests import Request

    from app.api.routes.communities import client_fingerprint

    def request(peer: str, forwarded: str | None = None) -> Request:
        headers = [(b"x-forwarded-for", forwarded.encode())] if forwarded else []
        return Request({"type": "http", "client": (peer, 1234), "headers": headers})

    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", False)
    assert client_fingerprint(request("172.18.0.5"), None).ip is None
    assert client_fingerprint(request("8.8.8.8", "1.2.3.4"), "dev").ip == "8.8.8.8"
    monkeypatch.setattr(settings, "TRUST_PROXY_HEADERS", True)
    # The client may prepend anything; only the proxy-appended last hop counts.
    spoofed = client_fingerprint(request("172.18.0.5", "9.9.9.9, 8.8.4.4"), None)
    assert spoofed.ip == "8.8.4.4"


def test_replayed_key_after_ban_is_not_a_join(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    code = code_of(client, owner_headers, community_id)["code"]
    member, member_headers = authenticated_user(client, db)
    assert join(client, member_headers, code, key="same-key").status_code == 200
    client.post(
        f"{API}/communities/{community_id}/members/{member.id}:ban",
        headers=owner_headers,
    )
    replay = join(client, member_headers, code, key="same-key")
    assert replay.status_code == 404
    assert problem(replay) == ("INVITE_UNAVAILABLE", "邀请码不可用")


def test_banned_viewer_cannot_tell_ban_from_preview(
    client: TestClient, db: Session
) -> None:
    _, owner_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    code = code_of(client, owner_headers, community_id)["code"]
    banned, banned_headers = authenticated_user(client, db)
    assert join(client, banned_headers, code).status_code == 200
    client.post(
        f"{API}/communities/{community_id}/members/{banned.id}:ban",
        headers=owner_headers,
    )
    preview = client.get(f"{API}/invite-codes/{code}/preview", headers=banned_headers)
    assert problem(preview) == ("INVITE_UNAVAILABLE", "邀请码不可用")
