import uuid

from sqlmodel import Session

from app.agent.models import (
    Connection,
    DemandRequest,
    MatchCandidate,
    MatchRun,
    Offer,
)


def make_connection(
    db: Session,
    requester_id: uuid.UUID,
    recipient_id: uuid.UUID,
    *,
    status: str = "ACCEPTED",
) -> Connection:
    """A real (FK-valid) connection between two users, i.e. 联系人."""

    request = DemandRequest(owner_id=requester_id, raw_text="找人", goal="找人")
    offer = Offer(owner_id=recipient_id, title="可以帮忙")
    db.add(request)
    db.add(offer)
    db.flush()
    run = MatchRun(
        request_id=request.id,
        request_version=1,
        owner_id=requester_id,
        idempotency_key=uuid.uuid4().hex,
        request_snapshot={},
        config_snapshot={},
    )
    db.add(run)
    db.flush()
    candidate = MatchCandidate(
        match_run_id=run.id,
        offer_id=offer.id,
        candidate_owner_id=recipient_id,
        rank=1,
        features={},
        score=1.0,
        evidence_snapshot={},
    )
    db.add(candidate)
    db.flush()
    connection = Connection(
        request_id=request.id,
        offer_id=offer.id,
        match_run_id=run.id,
        candidate_id=candidate.id,
        requester_id=requester_id,
        recipient_id=recipient_id,
        idempotency_key=uuid.uuid4().hex,
        status=status,
        initial_message="你好",
    )
    db.add(connection)
    db.commit()
    return connection
