import uuid

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import Offer, OutboxEvent, SearchEmbedding
from app.community.models import (
    CommunityProfileProjection,
    CommunityProfileProjectionVersion,
)
from app.core.config import settings
from app.worker import handle_outbox_event
from tests.community.test_communities import (
    authenticated_user,
    create_community,
    current_code,
    join_code,
)


def profile_payload() -> dict[str, object]:
    return {
        "headline": "React frontend engineer",
        "bio": "Private biography must not be exposed unless selected",
        "skills": ["React", "TypeScript", "React"],
        "interests": ["AI Native"],
        "availability": {"status": "open_to_collaborate"},
        "location_scope": {"city": "Beijing", "remote": True},
        "shared_fields": [
            "headline",
            "skills",
            "availability",
            "approved_summary",
        ],
        "approved_summary": "愿意参与 AI 产品前端开发",
        "source_memory_ids": [],
    }


def test_projection_is_community_scoped_versioned_and_redacted(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    member, member_headers = authenticated_user(client, db)
    outsider, outsider_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    community_id = str(community["id"])
    invite = current_code(client, owner_headers, community_id)
    assert (
        join_code(
            client, member_headers, str(invite["token"]), key="profile-member"
        ).status_code
        == 200
    )

    created = client.put(
        f"{settings.API_V1_STR}/communities/{community_id}/profile/me",
        headers=member_headers,
        json=profile_payload(),
    )
    assert created.status_code == 200, created.text
    assert created.json()["status"] == "DRAFT"
    assert created.json()["skills"] == ["react", "typescript"]
    version = created.json()["version"]

    missing_etag = client.put(
        f"{settings.API_V1_STR}/communities/{community_id}/profile/me",
        headers=member_headers,
        json=profile_payload(),
    )
    assert missing_etag.status_code == 428

    published = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/profile/me:publish",
        headers={**member_headers, "If-Match": f'"{version}"'},
    )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "PUBLISHED"
    projection_id = uuid.UUID(published.json()["id"])

    visible = client.get(
        f"{settings.API_V1_STR}/communities/{community_id}/members/{member.id}/profile",
        headers=owner_headers,
    )
    assert visible.status_code == 200, visible.text
    assert visible.json()["headline"] == "React frontend engineer"
    assert visible.json()["skills"] == ["react", "typescript"]
    assert visible.json()["bio"] is None
    assert "source_memory_ids" not in visible.json()

    hidden = client.get(
        f"{settings.API_V1_STR}/communities/{community_id}/members/{member.id}/profile",
        headers=outsider_headers,
    )
    assert hidden.status_code == 404
    assert outsider.id != owner.id

    versions = db.exec(
        select(CommunityProfileProjectionVersion).where(
            CommunityProfileProjectionVersion.projection_id == projection_id
        )
    ).all()
    assert [item.change_type for item in versions] == ["CREATED", "PUBLISHED"]


def test_projection_embedding_capability_and_revocation(
    client: TestClient, db: Session
) -> None:
    owner, owner_headers = authenticated_user(client, db)
    member, member_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    community_id = str(community["id"])
    invite = current_code(client, owner_headers, community_id)
    assert (
        join_code(
            client, member_headers, str(invite["token"]), key="capability-member"
        ).status_code
        == 200
    )
    draft = client.put(
        f"{settings.API_V1_STR}/communities/{community_id}/profile/me",
        headers=member_headers,
        json=profile_payload(),
    )
    published = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/profile/me:publish",
        headers={**member_headers, "If-Match": f'"{draft.json()["version"]}"'},
    )
    assert published.status_code == 200
    projection_id = uuid.UUID(published.json()["id"])

    event = db.exec(
        select(OutboxEvent).where(
            OutboxEvent.aggregate_id == projection_id,
            OutboxEvent.event_type == "community.profile.published",
        )
    ).one()
    handle_outbox_event(db, event)
    db.commit()
    embedding = db.exec(
        select(SearchEmbedding).where(
            SearchEmbedding.resource_type == "COMMUNITY_PROFILE",
            SearchEmbedding.resource_id == projection_id,
        )
    ).one()
    assert embedding.owner_id == member.id

    capability = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/capabilities",
        headers={**member_headers, "Idempotency-Key": "react-capability"},
        json={
            "title": "React 前端开发",
            "description": "可以参与 AI Native 项目",
            "tags": ["React", "TypeScript"],
            "projection_id": str(projection_id),
            "capacity": 1,
        },
    )
    assert capability.status_code == 201, capability.text
    assert capability.json()["kind"] == "CAPABILITY"
    assert capability.json()["visibility_scope"] == "COMMUNITY"
    offer_id = uuid.UUID(capability.json()["id"])
    activated = client.post(
        f"{settings.API_V1_STR}/offers/{offer_id}:activate",
        headers=member_headers,
    )
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "ACTIVE"

    revoked = client.post(
        f"{settings.API_V1_STR}/communities/{community_id}/profile/me:revoke",
        headers={
            **member_headers,
            "If-Match": f'"{published.json()["version"]}"',
        },
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["status"] == "REVOKED"
    offer = db.get(Offer, offer_id)
    assert offer is not None
    assert offer.status == "PAUSED"

    revoke_event = db.exec(
        select(OutboxEvent).where(
            OutboxEvent.aggregate_id == projection_id,
            OutboxEvent.event_type == "community.profile.revoked",
        )
    ).one()
    handle_outbox_event(db, revoke_event)
    db.commit()
    assert (
        db.exec(
            select(SearchEmbedding).where(
                SearchEmbedding.resource_type == "COMMUNITY_PROFILE",
                SearchEmbedding.resource_id == projection_id,
            )
        ).first()
        is None
    )
    assert (
        client.get(
            f"{settings.API_V1_STR}/communities/{community_id}/members/{member.id}/profile",
            headers=owner_headers,
        ).status_code
        == 404
    )


def test_projection_rejects_foreign_memory_source(
    client: TestClient, db: Session
) -> None:
    _, owner_headers = authenticated_user(client, db)
    _, member_headers = authenticated_user(client, db)
    community = create_community(client, owner_headers)
    community_id = str(community["id"])
    invite = current_code(client, owner_headers, community_id)
    assert (
        join_code(
            client, member_headers, str(invite["token"]), key="memory-source-member"
        ).status_code
        == 200
    )
    payload = profile_payload()
    payload["source_memory_ids"] = [str(uuid.uuid4())]
    response = client.put(
        f"{settings.API_V1_STR}/communities/{community_id}/profile/me",
        headers=member_headers,
        json=payload,
    )
    assert response.status_code == 409
    assert db.exec(select(CommunityProfileProjection)).all() is not None
