"""注销账号在用过之后也能成功（停用 + 匿名化，不硬删）。"""

import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.community.models import Community, CommunityMembership
from app.models import User
from tests.community.test_communities import authenticated_user, create_community
from tests.tiros.test_invite_codes import code_of, join

API = "/api/v1"


def test_used_account_can_be_deleted(client: TestClient, db: Session) -> None:
    owner, owner_headers = authenticated_user(client, db)
    user, headers = authenticated_user(client, db)
    old_email = user.email
    community = create_community(client, owner_headers)
    assert (
        join(
            client,
            headers,
            code_of(client, owner_headers, str(community["id"]))["code"],
        ).status_code
        == 200
    )
    solo = create_community(client, headers)
    session_created = client.post(
        f"{API}/agent/sessions", headers=headers, json={"title": "x"}
    )
    assert session_created.status_code == 201
    assert (
        client.put(f"{API}/users/{owner.id}/follow", headers=headers).status_code == 200
    )

    deleted = client.delete(f"{API}/users/me", headers=headers)
    assert deleted.status_code == 200, deleted.text
    db.expire_all()
    stored = db.get(User, user.id)
    assert stored is not None and not stored.is_active and stored.email != old_email
    assert client.get(f"{API}/users/me", headers=headers).status_code in (
        400,
        401,
        403,
        404,
    )
    assert (
        client.get(f"{API}/users/{user.id}/page", headers=owner_headers).status_code
        == 404
    )
    summary = client.get(
        f"{API}/users/{owner.id}/follows/summary", headers=owner_headers
    ).json()
    assert summary["followers_count"] == 0
    members = client.get(
        f"{API}/communities/{community['id']}/directory", headers=owner_headers
    ).json()
    assert str(user.id) not in [item["user_id"] for item in members["items"]]
    assert (
        client.get(f"{API}/communities/{solo['id']}", headers=owner_headers).status_code
        == 404
    )
    again = client.post(
        f"{API}/users/signup",
        json={
            "email": old_email,
            "password": "another-password-1",
            "terms_version": "2026-12-01",
            "cross_border_consent": True,
        },
    )
    assert again.status_code == 200, again.text


def _join(
    client: TestClient,
    owner_headers: dict[str, str],
    community_id: str,
    headers: dict[str, str],
) -> None:
    code = code_of(client, owner_headers, community_id)["code"]
    assert join(client, headers, code).status_code == 200


def _membership(
    db: Session, community_id: str, user_id: uuid.UUID
) -> CommunityMembership:
    found = db.exec(
        select(CommunityMembership).where(
            CommunityMembership.community_id == uuid.UUID(community_id),
            CommunityMembership.user_id == user_id,
        )
    ).one()
    db.refresh(found)
    return found


def test_owner_leaving_hands_group_to_earliest_admin(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    first, first_headers = authenticated_user(client, db)
    admin, admin_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    _join(client, owner_headers, community_id, first_headers)
    _join(client, owner_headers, community_id, admin_headers)
    promoted = _membership(db, community_id, admin.id)
    promoted.role = "MODERATOR"
    db.add(promoted)
    db.commit()

    assert client.delete(f"{API}/users/me", headers=owner_headers).status_code == 200
    db.expire_all()
    community = db.get(Community, uuid.UUID(community_id))
    assert community is not None
    assert community.status == "ACTIVE" and community.owner_id == admin.id
    assert _membership(db, community_id, admin.id).role == "OWNER"
    assert _membership(db, community_id, first.id).role == "MEMBER"
    left = _membership(db, community_id, owner.id)
    assert left.status == "LEFT" and left.role == "MEMBER"


def test_owner_leaving_hands_group_to_earliest_member(
    client: TestClient, db: Session
) -> None:
    _, owner_headers = authenticated_user(client, db)
    first, first_headers = authenticated_user(client, db)
    _, second_headers = authenticated_user(client, db)
    community_id = str(create_community(client, owner_headers)["id"])
    _join(client, owner_headers, community_id, first_headers)
    _join(client, owner_headers, community_id, second_headers)

    assert client.delete(f"{API}/users/me", headers=owner_headers).status_code == 200
    db.expire_all()
    community = db.get(Community, uuid.UUID(community_id))
    assert community is not None and community.owner_id == first.id
    assert _membership(db, community_id, first.id).role == "OWNER"
    # The new owner can run the group.
    assert (
        client.get(
            f"{API}/communities/{community_id}", headers=first_headers
        ).status_code
        == 200
    )


def test_directory_uses_registered_name_without_public_profile(
    client: TestClient, db: Session
) -> None:
    _, owner_headers = authenticated_user(client, db)
    member, member_headers = authenticated_user(client, db)
    member.full_name = "周同学"
    db.add(member)
    db.commit()
    community = create_community(client, owner_headers)
    code = code_of(client, owner_headers, str(community["id"]))["code"]
    assert join(client, member_headers, code).status_code == 200
    page = client.get(
        f"{API}/communities/{community['id']}/directory", headers=owner_headers
    )
    names = {item["user_id"]: item["display_name"] for item in page.json()["items"]}
    assert names[str(member.id)] == "周同学"
    found = client.get(
        f"{API}/communities/{community['id']}/directory",
        headers=owner_headers,
        params={"q": "周同"},
    )
    assert [item["user_id"] for item in found.json()["items"]] == [str(member.id)]


def test_profile_get_or_create_is_idempotent(client: TestClient, db: Session) -> None:
    from app.marketplace.service import get_or_create_profile

    user, _ = authenticated_user(client, db)
    first = get_or_create_profile(db, user.id)
    second = get_or_create_profile(db, user.id)
    assert first.id == second.id
