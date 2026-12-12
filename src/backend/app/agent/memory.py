import uuid
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, select

from app.agent.models import MemoryItem, MemoryProposal, SearchEmbedding, utc_now
from app.search.service import encode_with_fallback, text_hash


class MemoryError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


ALLOWED_MEMORY_TYPES = {"SEMANTIC", "EPISODIC", "RELATIONSHIP"}


def propose_memory(
    session: Session,
    *,
    owner_id: uuid.UUID,
    memory_type: str,
    content: dict[str, Any],
    source_type: str,
    source_id: uuid.UUID | None,
    confidence: float,
    subject_type: str = "SELF",
    subject_id: uuid.UUID | None = None,
    visibility_scope: str = "PRIVATE",
    valid_from: datetime | None = None,
    valid_until: datetime | None = None,
    session_id: uuid.UUID | None = None,
    run_id: uuid.UUID | None = None,
) -> MemoryProposal:
    if memory_type not in ALLOWED_MEMORY_TYPES:
        raise MemoryError("INVALID_MEMORY_TYPE", "Unsupported memory type")
    if valid_from and valid_until and valid_until <= valid_from:
        raise MemoryError("INVALID_MEMORY_VALIDITY", "valid_until must follow valid_from")
    existing = session.exec(
        select(MemoryItem).where(
            MemoryItem.owner_id == owner_id,
            MemoryItem.memory_type == memory_type,
            MemoryItem.subject_type == subject_type,
            MemoryItem.subject_id == subject_id,
            MemoryItem.confirmation_status == "CONFIRMED",
            col(MemoryItem.revoked_at).is_(None),
        )
    ).all()
    content_keys = set(content) - {"text", "summary"}
    if source_type == "MEMORY_CORRECTION" and source_id is not None:
        conflicts = [str(memory.id) for memory in existing if memory.id == source_id]
    elif not content_keys:
        # Independent free-text facts share storage keys, not a semantic slot.
        conflicts = []
    else:
        conflicts = [
            str(memory.id)
            for memory in existing
            if content_keys & (set(memory.content) - {"text", "summary"})
            and memory.content != content
        ]
    proposal = MemoryProposal(
        owner_id=owner_id,
        session_id=session_id,
        run_id=run_id,
        proposal_type=memory_type,
        content=content,
        source_type=source_type,
        source_id=source_id,
        source_message_ids=[str(source_id)] if source_id else [],
        confidence=confidence,
        subject_type=subject_type,
        subject_id=subject_id,
        visibility_scope=visibility_scope,
        valid_from=valid_from,
        valid_until=valid_until,
        conflict_memory_ids=conflicts,
    )
    session.add(proposal)
    session.commit()
    session.refresh(proposal)
    return proposal


def decide_memory_proposal(
    session: Session,
    *,
    proposal: MemoryProposal,
    owner_id: uuid.UUID,
    approved: bool,
) -> MemoryItem | None:
    if proposal.owner_id != owner_id:
        raise MemoryError("MEMORY_PROPOSAL_NOT_FOUND", "Memory proposal not found", 404)
    if proposal.status != "PENDING":
        raise MemoryError(
            "MEMORY_PROPOSAL_ALREADY_DECIDED",
            "Memory proposal is no longer pending",
            409,
        )
    proposal.status = "APPROVED" if approved else "REJECTED"
    proposal.decided_at = utc_now()
    session.add(proposal)
    if not approved:
        session.commit()
        return None
    if proposal.proposal_type == "PROFILE_PATCH":
        memory_type = "SEMANTIC"
    elif proposal.proposal_type in ALLOWED_MEMORY_TYPES:
        memory_type = proposal.proposal_type
    else:
        raise MemoryError("INVALID_MEMORY_TYPE", "Unsupported memory proposal type")
    for memory_id in proposal.conflict_memory_ids:
        conflict = session.get(MemoryItem, uuid.UUID(memory_id))
        if conflict and conflict.owner_id == owner_id and conflict.revoked_at is None:
            conflict.confirmation_status = "SUPERSEDED"
            conflict.revoked_at = utc_now()
            conflict.version += 1
            session.add(conflict)
    item = MemoryItem(
        owner_id=owner_id,
        memory_type=memory_type,
        subject_type=proposal.subject_type,
        subject_id=proposal.subject_id,
        content=proposal.content,
        source_type=proposal.source_type,
        source_id=proposal.source_id or proposal.id,
        confidence=proposal.confidence,
        confirmation_status="CONFIRMED",
        visibility_scope=proposal.visibility_scope,
        valid_from=proposal.valid_from,
        valid_until=proposal.valid_until,
    )
    session.add(item)
    session.flush()
    memory_text = str(item.content)
    embedding_call = encode_with_fallback(session, [memory_text], None)
    session.add(
        SearchEmbedding(
            resource_type="MEMORY",
            resource_id=item.id,
            owner_id=owner_id,
            text_hash=text_hash(memory_text),
            model_version=embedding_call.model_version,
            template_version="memory-v1",
            embedding=embedding_call.values[0],
        )
    )
    session.commit()
    session.refresh(item)
    return item


def explain_memory(memory: MemoryItem) -> dict[str, Any]:
    return {
        "memory_id": str(memory.id),
        "why_remembered": "用户确认了由可追溯来源生成的记忆建议。",
        "source_type": memory.source_type,
        "source_id": str(memory.source_id) if memory.source_id else None,
        "confidence": memory.confidence,
        "valid_from": memory.valid_from,
        "valid_until": memory.valid_until,
        "version": memory.version,
    }
