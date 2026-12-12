from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app.agent.models import DemandRequest, InteractionEvent
from app.learning.dataset import training_rows
from app.synthetic_data import SYNTHETIC_MARKER, seed_synthetic_data


def test_synthetic_pilot_data_is_explicit_idempotent_and_trainable(
    db: Session,
) -> None:
    with pytest.raises(RuntimeError, match="explicit opt-in"):
        seed_synthetic_data(db)

    created = seed_synthetic_data(db, allow=True)
    assert created.created is True
    assert created.users == 10
    assert created.offers == 4
    assert created.requests == 6
    assert created.candidates == 24

    requests = db.exec(select(DemandRequest)).all()
    synthetic_requests = [
        request
        for request in requests
        if request.structured_data.get("dataset") == SYNTHETIC_MARKER
    ]
    assert len(synthetic_requests) == 6
    assert all(
        request.structured_data["synthetic"] is True for request in synthetic_requests
    )

    events = db.exec(select(InteractionEvent)).all()
    synthetic_events = [event for event in events if event.payload.get("synthetic")]
    assert synthetic_events
    rows = training_rows(
        db,
        cutoff_at=max(event.occurred_at for event in synthetic_events)
        + timedelta(seconds=1),
    )
    assert len(rows) == 24
    assert {row["label"] for row in rows} == {1, 2, 4}

    replay = seed_synthetic_data(db, allow=True)
    assert replay.created is False
    assert len(db.exec(select(DemandRequest)).all()) == len(requests)
