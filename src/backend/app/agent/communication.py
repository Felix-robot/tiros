import re
import uuid
from datetime import timedelta
from typing import Any

from sqlmodel import Session, select

from app.agent.models import (
    AssistantArtifact,
    Connection,
    InteractionEvent,
    MatchCandidate,
    OutcomeFollowup,
    utc_now,
)


class CommunicationError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


CONTACT_PATTERN = re.compile(
    r"(?:[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?:\+?\d[\d -]{7,}\d))"
)


def _connection_for_user(
    session: Session, connection_id: uuid.UUID, user_id: uuid.UUID
) -> tuple[Connection, MatchCandidate]:
    connection = session.get(Connection, connection_id)
    if not connection or user_id not in {
        connection.requester_id,
        connection.recipient_id,
    }:
        raise CommunicationError("CONNECTION_NOT_FOUND", "Connection not found", 404)
    candidate = session.get(MatchCandidate, connection.candidate_id)
    if not candidate:
        raise CommunicationError(
            "MATCH_EVIDENCE_MISSING", "Match evidence missing", 409
        )
    return connection, candidate


def create_artifact(
    session: Session,
    *,
    owner_id: uuid.UUID,
    connection_id: uuid.UUID,
    artifact_type: str,
    notes: str | None = None,
) -> AssistantArtifact:
    connection, candidate = _connection_for_user(session, connection_id, owner_id)
    evidence = candidate.evidence_snapshot
    title = str(evidence.get("title", "本次合作"))
    if artifact_type == "INVITATION_POLISH":
        content: dict[str, Any] = {
            "text": f"你好，看到你提供的“{title}”，希望围绕具体目标和时间安排进一步交流。"
        }
    elif artifact_type == "MEETING_AGENDA":
        content = {
            "title": f"关于“{title}”的会谈提纲",
            "items": ["双方目标和成功标准", "范围、时间与可用性", "下一步和负责人"],
        }
    elif artifact_type == "MEETING_SUMMARY":
        if not notes:
            raise CommunicationError(
                "MEETING_NOTES_REQUIRED", "Meeting notes are required"
            )
        content = {"summary": notes.strip(), "source": "USER_PROVIDED_NOTES"}
    elif artifact_type == "ACTION_ITEMS":
        if not notes:
            raise CommunicationError(
                "MEETING_NOTES_REQUIRED", "Meeting notes are required"
            )
        items = [item.strip() for item in re.split(r"[。；;\n]", notes) if item.strip()]
        content = {"items": items[:20]}
    elif artifact_type == "FOLLOWUP":
        content = {"text": f"想回访一下关于“{title}”的进展，是否需要调整下一步安排？"}
    else:
        raise CommunicationError("INVALID_ARTIFACT_TYPE", "Unsupported artifact type")
    serialized = str(content)
    artifact = AssistantArtifact(
        owner_id=owner_id,
        connection_id=connection.id,
        artifact_type=artifact_type,
        content=content,
        evidence=[
            {
                "candidate_id": str(candidate.id),
                "offer_id": str(candidate.offer_id),
                "title": title,
                "offer_version": evidence.get("offer_version"),
            }
        ],
        contains_contact_data=bool(CONTACT_PATTERN.search(serialized)),
    )
    session.add(artifact)
    session.commit()
    session.refresh(artifact)
    return artifact


def ensure_outcome_followup(
    session: Session, *, connection_id: uuid.UUID, owner_id: uuid.UUID
) -> OutcomeFollowup:
    connection, _ = _connection_for_user(session, connection_id, owner_id)
    existing = session.exec(
        select(OutcomeFollowup).where(
            OutcomeFollowup.connection_id == connection.id,
            OutcomeFollowup.owner_id == owner_id,
        )
    ).first()
    if existing:
        return existing
    followup = OutcomeFollowup(
        connection_id=connection.id,
        owner_id=owner_id,
        due_at=utc_now() + timedelta(days=7),
    )
    session.add(followup)
    session.commit()
    session.refresh(followup)
    return followup


def complete_outcome_followup(
    session: Session,
    *,
    followup: OutcomeFollowup,
    owner_id: uuid.UUID,
    outcome: str,
    notes: str | None,
) -> OutcomeFollowup:
    if followup.owner_id != owner_id:
        raise CommunicationError("OUTCOME_NOT_FOUND", "Outcome followup not found", 404)
    connection, _ = _connection_for_user(session, followup.connection_id, owner_id)
    followup.outcome = outcome
    followup.notes = notes
    followup.status = "COMPLETED"
    followup.completed_at = utc_now()
    session.add(followup)
    event_key = f"outcome-followup:{followup.id}:completed"
    existing = session.exec(
        select(InteractionEvent).where(
            InteractionEvent.actor_id == owner_id,
            InteractionEvent.idempotency_key == event_key,
        )
    ).first()
    if not existing:
        session.add(
            InteractionEvent(
                actor_id=owner_id,
                idempotency_key=event_key,
                event_type="OUTCOME_REPORTED",
                request_id=connection.request_id,
                offer_id=connection.offer_id,
                match_run_id=connection.match_run_id,
                candidate_id=connection.candidate_id,
                connection_id=connection.id,
                payload={"outcome": outcome},
            )
        )
    session.commit()
    session.refresh(followup)
    return followup
