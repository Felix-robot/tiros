import hashlib
import json
import math
import uuid
from collections import defaultdict
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, select

from app.agent.models import InteractionEvent, MatchCandidate, MatchRun
from app.learning.features import feature_record, rule_score


class TrainingDataError(ValueError):
    pass


def training_rows(session: Session, *, cutoff_at: datetime) -> list[dict[str, Any]]:
    runs = session.exec(
        select(MatchRun).where(MatchRun.created_at <= cutoff_at)
    ).all()
    run_by_id = {run.id: run for run in runs}
    if not run_by_id:
        return []
    candidates = session.exec(
        select(MatchCandidate).where(
            col(MatchCandidate.match_run_id).in_(list(run_by_id))
        )
    ).all()
    events = session.exec(
        select(InteractionEvent).where(
            col(InteractionEvent.match_run_id).in_(list(run_by_id)),
            InteractionEvent.occurred_at <= cutoff_at,
        )
    ).all()
    events_by_candidate: dict[uuid.UUID, list[InteractionEvent]] = defaultdict(list)
    for event in events:
        if event.candidate_id is not None:
            events_by_candidate[event.candidate_id].append(event)

    rows: list[dict[str, Any]] = []
    for candidate in candidates:
        candidate_events = events_by_candidate[candidate.id]
        exposures = [
            event for event in candidate_events if event.event_type == "RESULT_EXPOSED"
        ]
        if not exposures:
            # An unexposed candidate is not a negative training example.
            continue
        run = run_by_id[candidate.match_run_id]
        label = 1
        for event in candidate_events:
            if event.event_type == "INVITATION_SENT":
                label = max(label, 2)
            elif event.event_type == "INVITATION_ACCEPTED":
                label = max(label, 3)
            elif event.event_type == "OUTCOME_REPORTED":
                outcome = str(event.payload.get("outcome", "")).upper()
                if outcome in {"SUCCESS", "PARTIAL", "VALUABLE"}:
                    label = 4
                elif outcome in {"NOT_RELEVANT", "IRRELEVANT", "MISMATCH"}:
                    label = 0
        position = min(int(event.payload.get("position", candidate.rank)) for event in exposures)
        # Down-weight weak exposure-only labels and counter position propensity for
        # explicit signals without treating unseen rows as negatives.
        weight = 0.25 if label == 1 else min(3.0, max(1.0, math.log2(position + 1)))
        request_type = str(run.request_snapshot.get("structured_data", {}).get(
            "request_type", "OTHER"
        ))
        circles = run.request_snapshot.get("circle_ids") or ["NONE"]
        features = feature_record(candidate.features)
        baseline_weights = run.config_snapshot.get("weights", {})
        rows.append(
            {
                "request_id": str(run.request_id),
                "match_run_id": str(run.id),
                "candidate_id": str(candidate.id),
                "offer_id": str(candidate.offer_id),
                "candidate_owner_id": str(candidate.candidate_owner_id),
                "event_time": min(event.occurred_at for event in exposures).isoformat(),
                "request_type": request_type,
                "circle": str(circles[0]),
                "position": position,
                "label": label,
                "weight": weight,
                "features": features,
                "baseline_score": rule_score(features, baseline_weights),
                "baseline_rank": candidate.rank,
            }
        )
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["request_id"])].append(row)
    result = [row for values in grouped.values() if len(values) >= 2 for row in values]
    return sorted(
        result,
        key=lambda row: (
            str(row["event_time"]),
            str(row["request_id"]),
            int(row["baseline_rank"]),
        ),
    )


def rows_hash(rows: list[dict[str, Any]]) -> str:
    raw = json.dumps(rows, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()
