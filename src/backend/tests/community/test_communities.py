import uuid
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from fastapi.testclient import TestClient
from httpx import Response
from sqlmodel import Session, col, select

from app import crud
from app.agent.models import OutboxEvent
from app.community.models import CommunityInvite, CommunityInviteRedemption
from app.community.service import token_hash
from app.core.config import settings
from app.models import User, UserCreate
from app.notifications.models import UserNotification
from app.worker import handle_outbox_event
from tests.utils.user import user_authentication_headers


def authenticated_user(
    client: TestClient, db: Session, *, domain: str = "example.com"
) -> tuple[User, dict[str, str]]:
    password = "community-test-password"
    email = f"community-{uuid.uuid4().hex}@{domain}"
    user = crud.create_user(
        session=db, user_create=UserCreate(email=email, password=password)
    )
    return user, user_authentication_headers(
        client=client, email=email, password=password
    )


def create_community(client: TestClient, headers: dict[str, str]) -> dict[str, object]:
    response = client.post(
        f"{settings.API_V1_STR}/communities",
        headers=headers,
        json={
            "name": "AI Native Builders",
            "slug": f"ai-native-{uuid.uuid4().hex[:8]}",
            "description": "Find trusted collaborators",
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, object], response.json())


@pytest.mark.usefixtures("v6_features")
def test_community_kind_and_versioned_settings(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    _, member_headers = authenticated_user(client, db)
    _, outsider_headers = authenticated_user(client, db)
    created = client.post(
        f"{settings.API_V1_STR}/communities", headers=owner_headers,
        json={"name": "Builder cohort", "kind": "PROJECT"},
    )
    assert created.status_code == 201, created.text
    community = created.json()
    assert community["kind"] == "PROJECT"
    community_id = community["id"]
    invite = create_invite(client, owner_headers, community_id)
    assert redeem(client, member_headers, str(invite["token"]), key="member-kind").status_code == 200

    url = f"{settings.API_V1_STR}/communities/{community_id}"
    change = {"name": "Builder group", "kind": "GROUP", "description": "New description"}
    assert client.patch(url, headers=owner_headers, json=change).status_code == 428
    assert client.patch(url, headers={**member_headers, "If-Match": "1"}, json=change).status_code == 404
    assert client.patch(url, headers={**outsider_headers, "If-Match": "1"}, json=change).status_code == 404
    updated = client.patch(url, headers={**owner_headers, "If-Match": "1"}, json=change)
    assert updated.status_code == 200, updated.text
    assert updated.json()["kind"] == "GROUP"
    assert updated.json()["version"] == 2
    assert client.patch(url, headers={**owner_headers, "If-Match": "1"}, json=change).status_code == 412
    visible = client.get(url, headers=member_headers)
    assert visible.status_code == 200
    assert visible.json()["name"] == "Builder group"
    assert visible.json()["description"] == "New description"
    assert client.post(f"{settings.API_V1_STR}/communities", headers=owner_headers,
                       json={"name": "Invalid", "kind": "CHAT"}).status_code == 422


@pytest.mark.usefixtures("v6_features")
def test_join_approval_never_redeems_directly(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    _, applicant_headers = authenticated_user(client, db)
    _, outsider_headers = authenticated_user(client, db)
    created = client.post(
        f"{settings.API_V1_STR}/communities", headers=owner_headers,
        json={"name": "Review group", "join_policy": "REQUEST_APPROVAL"},
    )
    assert created.status_code == 201, created.text
    community_id = created.json()["id"]
    invite = create_invite(client, owner_headers, community_id, max_uses=1)
    token = str(invite["token"])
    preview = client.get(f"{settings.API_V1_STR}/community-invites/{token}/preview")
    assert preview.status_code == 200
    assert preview.json()["join_policy"] == "REQUEST_APPROVAL"
    assert redeem(client, applicant_headers, token, key="approval-bypass").status_code == 409
    request_url = f"{settings.API_V1_STR}/community-invites/{token}:request"
    requested = client.post(request_url, headers=applicant_headers)
    assert requested.status_code == 200, requested.text
    data = requested.json()
    assert data["status"] == "PENDING"
    assert client.post(request_url, headers=applicant_headers).json()["id"] == data["id"]
    assert client.get(f"{settings.API_V1_STR}/communities/{community_id}",
                      headers=applicant_headers).status_code == 404
    listing = f"{settings.API_V1_STR}/communities/{community_id}/join-requests"
    assert client.get(listing, headers=applicant_headers).status_code == 404
    assert len(client.get(listing, headers=owner_headers).json()) == 1
    approve = f"{settings.API_V1_STR}/join-requests/{data['id']}:approve"
    assert client.post(approve, headers={**outsider_headers, "If-Match": "1"}).status_code == 404
    approved = client.post(approve, headers={**owner_headers, "If-Match": "1"})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "APPROVED"
    assert client.post(approve, headers={**owner_headers, "If-Match": "1"}).status_code == 412
    assert client.get(listing, headers=owner_headers).json() == []
    assert client.get(f"{settings.API_V1_STR}/communities/{community_id}",
                      headers=applicant_headers).status_code == 200
    assert redeem(client, outsider_headers, token, key="approval-exhausted").status_code == 404
    events = db.exec(select(OutboxEvent).where(
        OutboxEvent.aggregate_id == uuid.UUID(data["id"]),
    )).all()
    assert {event.event_type for event in events} == {
        "community.join_requested", "community.join_approved",
    }
    for event in events:
        handle_outbox_event(db, event)
        handle_outbox_event(db, event)
    db.commit()
    notifications = db.exec(select(UserNotification).where(
        col(UserNotification.event_id).in_([event.id for event in events]),
    )).all()
    assert len(notifications) == 2


@pytest.mark.usefixtures("v6_features")
def test_join_approval_rejection_and_reapply(client: TestClient, db: Session) -> None:
    _, owner_headers = authenticated_user(client, db)
    _, applicant_headers = authenticated_user(client, db)
    community = client.post(
        f"{settings.API_V1_STR}/communities", headers=owner_headers,
        json={"name": "Review group", "join_policy": "REQUEST_APPROVAL"},
    ).json()
    invite = create_invite(client, owner_headers, community["id"])
    request_url = f"{settings.API_V1_STR}/community-invites/{invite['token']}:request"
    first = client.post(request_url, headers=applicant_headers).json()
    reject = f"{settings.API_V1_STR}/join-requests/{first['id']}:reject"
    denied = client.post(reject, headers={**owner_headers, "If-Match": "1"})
    assert denied.status_code == 200
    assert denied.json()["status"] == "REJECTED"
    assert client.get(f"{settings.API_V1_STR}/communities/{community['id']}",
                      headers=applicant_headers).status_code == 404
    second = client.post(request_url, headers=applicant_headers)
    assert second.status_code == 200
    assert second.json()["id"] == first["id"]
    assert second.json()["version"] == 3
    assert client.post(f"{settings.API_V1_STR}/join-requests/{first['id']}:approve",
                       headers={**owner_headers, "If-Match": "1"}).status_code == 412


def create_invite(
    client: TestClient,
    headers: dict[str, str],
    community_id: str,
    *,
    max_uses: int = 2,
    allowed_domains: list[str] | None = None,
) -> dict[str, object]:
    response = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/invites",
        headers=headers,
        json={
            "source": "AI_NATIVE_GROUP",
            "max_uses": max_uses,
            "expires_at": (datetime.now(UTC) + timedelta(hours=2)).isoformat(),
            "allowed_email_domains": allowed_domains or [],
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, object], response.json())


def current_code(
    client: TestClient,
    headers: dict[str, str],
    community_id: str,
) -> dict[str, object]:
    """The community's current 6-character invite code (Tiros MVP flow)."""

    response = client.get(
        f"{settings.API_V1_STR}/communities/{community_id}/invite-code",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    data = cast(dict[str, object], response.json())
    return {**data, "token": data["code"]}


def join_code(
    client: TestClient,
    headers: dict[str, str],
    code: str,
    *,
    key: str,
) -> Response:
    return cast(
        Response,
        client.post(
            f"{settings.API_V1_STR}/invite-codes/{code}:join",
            headers={**headers, "Idempotency-Key": key},
        ),
    )


@pytest.fixture
def legacy_invites(monkeypatch: pytest.MonkeyPatch) -> None:
    """The long-token invite path still exists behind a flag; test it there."""

    monkeypatch.setattr(settings, "LEGACY_INVITE_TOKENS_ENABLED", True)


def redeem(
    client: TestClient,
    headers: dict[str, str],
    token: str,
    *,
    key: str,
) -> Response:
    return cast(
        Response,
        client.post(
            f"{settings.API_V1_STR}/community-invites/{token}:redeem",
            headers={**headers, "Idempotency-Key": key},
        ),
    )


@pytest.mark.usefixtures("legacy_invites")
def test_community_invite_join_and_idempotency(client: TestClient, db: Session) -> None:
    owner, owner_headers = authenticated_user(client, db)
    member, member_headers = authenticated_user(client, db)
    outsider, outsider_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    community_id = str(community["id"])
    assert community["owner_id"] == str(owner.id)
    assert community["member_count"] == 1

    invite_payload = create_invite(client, owner_headers, community_id)
    assert invite_payload["source"] == "AI_NATIVE_GROUP"
    token = str(invite_payload["token"])
    invite_id = uuid.UUID(str(invite_payload["id"]))
    persisted = db.get(CommunityInvite, invite_id)
    assert persisted is not None
    assert persisted.token_hash == token_hash(token)
    assert token not in persisted.token_hash

    preview = client.get(f"{settings.API_V1_STR}/community-invites/{token}/preview")
    assert preview.status_code == 200
    assert preview.json()["community_name"] == "AI Native Builders"

    first = redeem(client, member_headers, token, key="join-member-once")
    assert first.status_code == 200, first.text
    assert first.json()["community_id"] == community_id
    assert first.json()["user_id"] == str(member.id)
    assert first.json()["status"] == "ACTIVE"

    repeated = redeem(client, member_headers, token, key="join-member-once")
    assert repeated.status_code == 200
    assert repeated.json()["id"] == first.json()["id"]
    db.refresh(persisted)
    assert persisted.used_count == 1
    redemptions = db.exec(
        select(CommunityInviteRedemption).where(
            CommunityInviteRedemption.user_id == member.id
        )
    ).all()
    assert len(redemptions) == 1

    visible = client.get(
        f"{settings.API_V1_STR}/communities/{community_id}", headers=member_headers
    )
    assert visible.status_code == 200
    assert visible.json()["member_count"] == 2
    listed = client.get(f"{settings.API_V1_STR}/communities", headers=member_headers)
    assert [item["id"] for item in listed.json()] == [community_id]

    hidden = client.get(
        f"{settings.API_V1_STR}/communities/{community_id}", headers=outsider_headers
    )
    assert hidden.status_code == 404
    assert (
        client.get(
            f"{settings.API_V1_STR}/communities", headers=outsider_headers
        ).json()
        == []
    )
    member_invite = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/invites",
        headers=member_headers,
        json={
            "max_uses": 1,
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        },
    )
    assert member_invite.status_code == 201
    assert visible.json()["invite_policy"] == "ALL"
    assert visible.json()["my_can_invite"] is True
    assert client.post(f"{settings.API_V1_STR}/communities/{community_id}/invites",
                       headers=outsider_headers, json={
                           "max_uses": 1,
                           "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
                       }).status_code == 404
    assert outsider.id != owner.id


@pytest.mark.usefixtures("v6_features")
def test_invite_policy_is_versioned_and_enforced(client: TestClient, db: Session) -> None:
    _, owner = authenticated_user(client, db)
    _, member = authenticated_user(client, db)
    project = client.post(f"{settings.API_V1_STR}/communities", headers=owner,
                          json={"name": "Project", "kind": "PROJECT"}).json()
    assert project["invite_policy"] == "ADMINS"
    community_id = project["id"]
    initial = create_invite(client, owner, community_id)
    assert redeem(client, member, str(initial["token"]), key="invite-policy-member").status_code == 200
    url = f"{settings.API_V1_STR}/communities/{community_id}"
    invite_url = f"{url}/invites"
    payload = {"max_uses": 1,
               "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()}
    assert client.get(url, headers=member).json()["my_can_invite"] is False
    assert client.post(invite_url, headers=member, json=payload).status_code == 404
    assert client.patch(url, headers={**member, "If-Match": "1"},
                        json={"invite_policy": "ALL"}).status_code == 404
    opened = client.patch(url, headers={**owner, "If-Match": "1"},
                          json={"invite_policy": "ALL"})
    assert opened.status_code == 200 and opened.json()["version"] == 2
    assert client.get(url, headers=member).json()["my_can_invite"] is True
    assert client.post(invite_url, headers=member, json=payload).status_code == 201
    assert client.patch(url, headers={**owner, "If-Match": "1"},
                        json={"invite_policy": "ADMINS"}).status_code == 412
    closed = client.patch(url, headers={**owner, "If-Match": "2"},
                          json={"invite_policy": "ADMINS"})
    assert closed.status_code == 200
    assert client.post(invite_url, headers=member, json=payload).status_code == 404


@pytest.mark.usefixtures("legacy_invites")
def test_invite_limits_domain_revoke_and_idempotency_conflict(
    client: TestClient, db: Session
) -> None:
    _, owner_headers = authenticated_user(client, db)
    _, member_headers = authenticated_user(client, db, domain="example.com")
    community = create_community(client, owner_headers)
    community_id = str(community["id"])

    restricted = create_invite(
        client,
        owner_headers,
        community_id,
        max_uses=1,
        allowed_domains=["university.edu"],
    )
    denied = redeem(
        client, member_headers, str(restricted["token"]), key="domain-denied"
    )
    assert denied.status_code == 403

    invite = create_invite(client, owner_headers, community_id, max_uses=1)
    token = str(invite["token"])
    joined = redeem(client, member_headers, token, key="join-limited")
    assert joined.status_code == 200
    _, another_headers = authenticated_user(client, db)
    exhausted = redeem(client, another_headers, token, key="join-exhausted")
    assert exhausted.status_code == 404

    other = create_invite(client, owner_headers, community_id, max_uses=1)
    conflict = redeem(client, member_headers, str(other["token"]), key="join-limited")
    assert conflict.status_code == 409

    revocable = create_invite(client, owner_headers, community_id, max_uses=1)
    revoke = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/invites/{revocable['id']}:revoke",
        headers=owner_headers,
    )
    assert revoke.status_code == 200
    assert revoke.json()["status"] == "REVOKED"
    assert (
        redeem(
            client,
            another_headers,
            str(revocable["token"]),
            key="revoked-invite",
        ).status_code
        == 404
    )


@pytest.mark.usefixtures("legacy_invites")
def test_roles_ban_leave_and_owner_protection(client: TestClient, db: Session) -> None:
    owner, owner_headers = authenticated_user(client, db)
    moderator, moderator_headers = authenticated_user(client, db)
    member, member_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    community_id = str(community["id"])
    invite = create_invite(client, owner_headers, community_id, max_uses=3)
    token = str(invite["token"])
    assert redeem(client, moderator_headers, token, key="join-mod").status_code == 200
    assert redeem(client, member_headers, token, key="join-user").status_code == 200

    promote = client.patch(
        f"{settings.API_V1_STR}/communities/{community_id}/members/{moderator.id}",
        headers=owner_headers,
        json={"role": "MODERATOR"},
    )
    assert promote.status_code == 200
    assert promote.json()["role"] == "MODERATOR"

    banned = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/members/{member.id}:ban",
        headers=moderator_headers,
    )
    assert banned.status_code == 200
    assert banned.json()["status"] == "BANNED"
    assert (
        client.get(
            f"{settings.API_V1_STR}/communities/{community_id}",
            headers=member_headers,
        ).status_code
        == 404
    )
    assert redeem(client, member_headers, token, key="banned-rejoin").status_code == 404

    cannot_ban_owner = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/members/{owner.id}:ban",
        headers=moderator_headers,
    )
    assert cannot_ban_owner.status_code == 404
    owner_leave = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/members/me:leave",
        headers=owner_headers,
    )
    assert owner_leave.status_code == 409

    moderator_leave = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/members/me:leave",
        headers=moderator_headers,
    )
    assert moderator_leave.status_code == 200
    assert moderator_leave.json()["status"] == "LEFT"
    assert (
        client.get(
            f"{settings.API_V1_STR}/communities/{community_id}",
            headers=moderator_headers,
        ).status_code
        == 404
    )
