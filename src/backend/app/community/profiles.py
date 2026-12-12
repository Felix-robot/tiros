import hashlib
import json
import uuid
from datetime import UTC

from sqlmodel import Session, col, select

from app.agent.models import (
    MemoryItem,
    Offer,
    OutboxEvent,
    Profile,
    SearchEmbedding,
)
from app.community.models import (
    CommunityProfileProjection,
    CommunityProfileProjectionVersion,
    utc_now,
)
from app.community.policy import active_membership_for
from app.community.schemas import (
    CommunityMemberProjectionPublic,
    CommunityProfileProjectionUpsert,
)
from app.community.service import CommunityError, community_for_member
from app.search.service import (
    EmbeddingProvider,
    HashingEmbeddingProvider,
    encode_with_fallback,
)


def _normalized(values: list[str]) -> list[str]:
    return list(dict.fromkeys(value.strip().lower() for value in values if value.strip()))


def projection_snapshot(projection: CommunityProfileProjection) -> dict[str, object]:
    return {
        "id": str(projection.id),
        "community_id": str(projection.community_id),
        "user_id": str(projection.user_id),
        "status": projection.status,
        "headline": projection.headline,
        "bio": projection.bio,
        "skills": projection.skills,
        "interests": projection.interests,
        "availability": projection.availability,
        "location_scope": projection.location_scope,
        "shared_fields": projection.shared_fields,
        "approved_summary": projection.approved_summary,
        "source_profile_version": projection.source_profile_version,
        "source_memory_ids": projection.source_memory_ids,
        "consent_version": projection.consent_version,
        "valid_until": (
            projection.valid_until.isoformat() if projection.valid_until else None
        ),
        "revoked_at": projection.revoked_at.isoformat() if projection.revoked_at else None,
        "version": projection.version,
    }


def _record_version(
    session: Session, projection: CommunityProfileProjection, change_type: str
) -> None:
    session.add(
        CommunityProfileProjectionVersion(
            projection_id=projection.id,
            community_id=projection.community_id,
            user_id=projection.user_id,
            version=projection.version,
            change_type=change_type,
            snapshot=projection_snapshot(projection),
        )
    )


def get_my_projection(
    session: Session, *, community_id: uuid.UUID, user_id: uuid.UUID
) -> CommunityProfileProjection | None:
    community_for_member(session, community_id=community_id, user_id=user_id)
    return session.exec(
        select(CommunityProfileProjection).where(
            CommunityProfileProjection.community_id == community_id,
            CommunityProfileProjection.user_id == user_id,
        )
    ).first()


def _validate_sources(
    session: Session,
    *,
    user_id: uuid.UUID,
    source_profile_version: int | None,
    source_memory_ids: list[uuid.UUID],
) -> None:
    if source_profile_version is not None:
        profile = session.exec(select(Profile).where(Profile.owner_id == user_id)).first()
        if not profile or profile.version != source_profile_version:
            raise CommunityError(
                "PROFILE_VERSION_INVALID", "Profile version is unavailable", 409
            )
    if source_memory_ids:
        memories = session.exec(
            select(MemoryItem).where(
                col(MemoryItem.id).in_(source_memory_ids),
                MemoryItem.owner_id == user_id,
                MemoryItem.confirmation_status == "CONFIRMED",
                col(MemoryItem.revoked_at).is_(None),
            )
        ).all()
        if {memory.id for memory in memories} != set(source_memory_ids):
            raise CommunityError(
                "MEMORY_SOURCE_INVALID", "Memory source is unavailable", 409
            )


def upsert_my_projection(
    session: Session,
    *,
    community_id: uuid.UUID,
    user_id: uuid.UUID,
    data: CommunityProfileProjectionUpsert,
    expected_version: int | None,
) -> CommunityProfileProjection:
    community_for_member(session, community_id=community_id, user_id=user_id)
    _validate_sources(
        session,
        user_id=user_id,
        source_profile_version=data.source_profile_version,
        source_memory_ids=data.source_memory_ids,
    )
    valid_until = data.valid_until
    if valid_until is not None:
        if valid_until.tzinfo is None:
            valid_until = valid_until.replace(tzinfo=UTC)
        if valid_until <= utc_now():
            raise CommunityError(
                "PROJECTION_EXPIRY_INVALID", "Projection expiry must be in the future"
            )
    projection = get_my_projection(
        session, community_id=community_id, user_id=user_id
    )
    if projection is None:
        if expected_version is not None:
            raise CommunityError(
                "PROJECTION_VERSION_MISMATCH", "Projection version changed", 412
            )
        projection = CommunityProfileProjection(
            community_id=community_id,
            user_id=user_id,
        )
        change_type = "CREATED"
    else:
        if expected_version is None:
            raise CommunityError(
                "IF_MATCH_REQUIRED", "If-Match is required for an existing projection", 428
            )
        if projection.version != expected_version:
            raise CommunityError(
                "PROJECTION_VERSION_MISMATCH", "Projection version changed", 412
            )
        projection.version += 1
        projection.consent_version += 1
        change_type = "UPDATED"
    projection.status = "DRAFT"
    projection.headline = data.headline
    projection.bio = data.bio
    projection.skills = _normalized(data.skills)
    projection.interests = _normalized(data.interests)
    projection.availability = data.availability
    projection.location_scope = data.location_scope
    projection.shared_fields = list(dict.fromkeys(data.shared_fields))
    projection.approved_summary = data.approved_summary
    projection.source_profile_version = data.source_profile_version
    projection.source_memory_ids = [str(item) for item in data.source_memory_ids]
    projection.valid_until = valid_until
    projection.revoked_at = None
    projection.updated_at = utc_now()
    session.add(projection)
    session.flush()
    _record_version(session, projection, change_type)
    session.commit()
    session.refresh(projection)
    return projection


def publish_my_projection(
    session: Session,
    *,
    community_id: uuid.UUID,
    user_id: uuid.UUID,
    expected_version: int,
) -> CommunityProfileProjection:
    projection = get_my_projection(
        session, community_id=community_id, user_id=user_id
    )
    if not projection:
        raise CommunityError("PROJECTION_NOT_FOUND", "Projection not found", 404)
    if projection.version != expected_version:
        raise CommunityError(
            "PROJECTION_VERSION_MISMATCH", "Projection version changed", 412
        )
    if not projection.shared_fields:
        raise CommunityError(
            "PROJECTION_EMPTY", "Select at least one field to share", 409
        )
    projection.status = "PUBLISHED"
    projection.revoked_at = None
    projection.updated_at = utc_now()
    projection.version += 1
    projection.consent_version += 1
    session.add(projection)
    _record_version(session, projection, "PUBLISHED")
    session.add(
        OutboxEvent(
            aggregate_type="community_profile_projection",
            aggregate_id=projection.id,
            event_type="community.profile.published",
            payload={
                "community_id": str(community_id),
                "user_id": str(user_id),
                "projection_version": projection.version,
            },
        )
    )
    session.commit()
    session.refresh(projection)
    return projection


def revoke_my_projection(
    session: Session,
    *,
    community_id: uuid.UUID,
    user_id: uuid.UUID,
    expected_version: int,
) -> CommunityProfileProjection:
    projection = get_my_projection(
        session, community_id=community_id, user_id=user_id
    )
    if not projection:
        raise CommunityError("PROJECTION_NOT_FOUND", "Projection not found", 404)
    if projection.version != expected_version:
        raise CommunityError(
            "PROJECTION_VERSION_MISMATCH", "Projection version changed", 412
        )
    if projection.status != "REVOKED":
        projection.status = "REVOKED"
        projection.revoked_at = utc_now()
        projection.updated_at = utc_now()
        projection.version += 1
        projection.consent_version += 1
        session.add(projection)
        for offer in session.exec(
            select(Offer).where(
                Offer.projection_id == projection.id,
                Offer.status == "ACTIVE",
            )
        ).all():
            offer.status = "PAUSED"
            offer.updated_at = utc_now()
            offer.version += 1
            session.add(offer)
            session.add(
                OutboxEvent(
                    aggregate_type="offer",
                    aggregate_id=offer.id,
                    event_type="OFFER_PAUSED",
                    payload={"offer_id": str(offer.id), "version": offer.version},
                )
            )
        _record_version(session, projection, "REVOKED")
        session.add(
            OutboxEvent(
                aggregate_type="community_profile_projection",
                aggregate_id=projection.id,
                event_type="community.profile.revoked",
                payload={
                    "community_id": str(community_id),
                    "user_id": str(user_id),
                    "projection_version": projection.version,
                },
            )
        )
        session.commit()
        session.refresh(projection)
    return projection


def projection_document(projection: CommunityProfileProjection) -> str:
    values: dict[str, object] = {
        "headline": projection.headline or "",
        "bio": projection.bio or "",
        "skills": projection.skills,
        "interests": projection.interests,
        "availability": projection.availability,
        "location_scope": projection.location_scope,
        "approved_summary": projection.approved_summary or "",
    }
    shared = {key: values[key] for key in projection.shared_fields if key in values}
    return json.dumps(shared, ensure_ascii=False, sort_keys=True)


def ensure_projection_embedding(
    session: Session,
    projection: CommunityProfileProjection,
    *,
    provider: EmbeddingProvider | None = None,
) -> SearchEmbedding | None:
    if projection.status != "PUBLISHED":
        return None
    document = projection_document(projection)
    digest = hashlib.sha256(document.encode()).hexdigest()
    fallback = HashingEmbeddingProvider()
    expected_model = provider.model_version if provider else fallback.model_version
    existing = session.exec(
        select(SearchEmbedding).where(
            SearchEmbedding.resource_type == "COMMUNITY_PROFILE",
            SearchEmbedding.resource_id == projection.id,
            SearchEmbedding.text_hash == digest,
            SearchEmbedding.model_version == expected_model,
        )
    ).first()
    if existing:
        return existing
    call = encode_with_fallback(session, [document], provider, fallback)
    for stale in session.exec(
        select(SearchEmbedding).where(
            SearchEmbedding.resource_type == "COMMUNITY_PROFILE",
            SearchEmbedding.resource_id == projection.id,
        )
    ).all():
        session.delete(stale)
    embedding = SearchEmbedding(
        resource_type="COMMUNITY_PROFILE",
        resource_id=projection.id,
        owner_id=projection.user_id,
        text_hash=digest,
        model_version=call.model_version,
        template_version="community-profile-v1",
        embedding=call.values[0],
    )
    session.add(embedding)
    session.flush()
    return embedding


def delete_projection_embeddings(
    session: Session, projection_id: uuid.UUID
) -> None:
    for embedding in session.exec(
        select(SearchEmbedding).where(
            SearchEmbedding.resource_type == "COMMUNITY_PROFILE",
            SearchEmbedding.resource_id == projection_id,
        )
    ).all():
        session.delete(embedding)


def member_projection_public(
    session: Session,
    *,
    community_id: uuid.UUID,
    viewer_id: uuid.UUID,
    target_user_id: uuid.UUID,
) -> CommunityMemberProjectionPublic:
    community_for_member(session, community_id=community_id, user_id=viewer_id)
    if not active_membership_for(session, community_id, target_user_id):
        raise CommunityError("MEMBER_PROFILE_NOT_FOUND", "Member profile not found", 404)
    projection = session.exec(
        select(CommunityProfileProjection).where(
            CommunityProfileProjection.community_id == community_id,
            CommunityProfileProjection.user_id == target_user_id,
            CommunityProfileProjection.status == "PUBLISHED",
        )
    ).first()
    if not projection:
        raise CommunityError("MEMBER_PROFILE_NOT_FOUND", "Member profile not found", 404)
    if projection.valid_until:
        valid_until = projection.valid_until
        if valid_until.tzinfo is None:
            valid_until = valid_until.replace(tzinfo=UTC)
        if valid_until <= utc_now():
            raise CommunityError(
                "MEMBER_PROFILE_NOT_FOUND", "Member profile not found", 404
            )
    values: dict[str, object] = {
        "user_id": projection.user_id,
        "consent_version": projection.consent_version,
    }
    for field_name in projection.shared_fields:
        values[field_name] = getattr(projection, field_name)
    return CommunityMemberProjectionPublic.model_validate(values)
