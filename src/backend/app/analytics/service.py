import hashlib
import json
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, select

from app.agent.models import (
    AgentApproval,
    AgentRun,
    AgentStep,
    AgentToolCall,
    Connection,
    DemandRequest,
    ExperimentAssignment,
    InteractionEvent,
    MatchRun,
    MemoryProposal,
    RequestVersion,
)


def stable_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def assign_experiment(
    session: Session, *, user_id: uuid.UUID, experiment_key: str
) -> ExperimentAssignment:
    existing = session.exec(
        select(ExperimentAssignment).where(
            ExperimentAssignment.user_id == user_id,
            ExperimentAssignment.experiment_key == experiment_key,
        )
    ).first()
    if existing:
        return existing
    digest = hashlib.sha256(f"{experiment_key}:{user_id}".encode()).digest()
    assignment = ExperimentAssignment(
        user_id=user_id,
        experiment_key=experiment_key,
        variant="AGENT" if digest[0] % 2 == 0 else "FORM",
    )
    session.add(assignment)
    session.commit()
    session.refresh(assignment)
    return assignment


def _seconds(start: datetime, end: datetime | None) -> float | None:
    return max(0.0, (end - start).total_seconds()) if end else None


def matching_funnel(session: Session) -> dict[str, Any]:
    requests = session.exec(select(DemandRequest)).all()
    runs = session.exec(select(MatchRun).order_by(col(MatchRun.created_at))).all()
    connections = session.exec(select(Connection)).all()
    outcomes = session.exec(
        select(InteractionEvent).where(
            InteractionEvent.event_type == "OUTCOME_REPORTED"
        )
    ).all()
    runs_by_request: dict[uuid.UUID, list[MatchRun]] = defaultdict(list)
    connections_by_request: dict[uuid.UUID, list[Connection]] = defaultdict(list)
    for run in runs:
        runs_by_request[run.request_id].append(run)
    for connection in connections:
        connections_by_request[connection.request_id].append(connection)
    successful_outcomes = {
        event.connection_id
        for event in outcomes
        if event.payload.get("outcome") in {"SUCCESS", "PARTIAL"}
    }
    candidate_times: list[float] = []
    valid_times: list[float] = []
    failure_reasons: Counter[str] = Counter()
    by_circle: dict[str, Counter[str]] = defaultdict(Counter)
    by_type: dict[str, Counter[str]] = defaultdict(Counter)
    requests_with_candidates = 0
    valid_request_ids: set[uuid.UUID] = set()
    for request in requests:
        request_runs = runs_by_request.get(request.id, [])
        first_candidate = next(
            (run for run in request_runs if run.candidate_count > 0), None
        )
        request_connections = connections_by_request.get(request.id, [])
        valid = [
            item
            for item in request_connections
            if item.status == "ACCEPTED" or item.id in successful_outcomes
        ]
        if first_candidate:
            requests_with_candidates += 1
            elapsed = _seconds(request.created_at, first_candidate.completed_at)
            if elapsed is not None:
                candidate_times.append(elapsed)
        else:
            failure_reasons["NO_CANDIDATE"] += 1
        if valid:
            valid_request_ids.add(request.id)
            elapsed = _seconds(
                request.created_at, min(item.updated_at for item in valid)
            )
            if elapsed is not None:
                valid_times.append(elapsed)
        elif request_connections:
            failure_reasons["NO_MUTUAL_ACCEPTANCE"] += 1
        elif first_candidate:
            failure_reasons["NO_CONNECTION_STARTED"] += 1
        circles = request.circle_ids or ["NONE"]
        request_type = str(request.structured_data.get("request_type", "OTHER"))
        for circle in circles:
            by_circle[str(circle)]["requests"] += 1
            by_circle[str(circle)]["with_candidates"] += int(
                first_candidate is not None
            )
            by_circle[str(circle)]["valid_connections"] += int(bool(valid))
            by_circle[str(circle)]["no_candidate"] += int(first_candidate is None)
            by_circle[str(circle)]["no_connection"] += int(
                first_candidate is not None and not request_connections
            )
            by_circle[str(circle)]["no_mutual_acceptance"] += int(
                bool(request_connections) and not valid
            )
        by_type[request_type]["requests"] += 1
        by_type[request_type]["with_candidates"] += int(first_candidate is not None)
        by_type[request_type]["valid_connections"] += int(bool(valid))
        by_type[request_type]["no_candidate"] += int(first_candidate is None)
        by_type[request_type]["no_connection"] += int(
            first_candidate is not None and not request_connections
        )
        by_type[request_type]["no_mutual_acceptance"] += int(
            bool(request_connections) and not valid
        )
    return {
        "request_count": len(requests),
        "requests_with_candidates": requests_with_candidates,
        "connection_count": len(connections),
        "valid_connection_count": len(valid_request_ids),
        "average_seconds_to_first_candidate": sum(candidate_times)
        / len(candidate_times)
        if candidate_times
        else None,
        "average_seconds_to_valid_connection": sum(valid_times) / len(valid_times)
        if valid_times
        else None,
        "failure_reasons": dict(failure_reasons),
        "by_circle": {key: dict(value) for key, value in by_circle.items()},
        "by_request_type": {key: dict(value) for key, value in by_type.items()},
    }


def agent_dashboard(session: Session) -> dict[str, Any]:
    runs = session.exec(select(AgentRun)).all()
    tool_calls = session.exec(select(AgentToolCall)).all()
    approvals = session.exec(select(AgentApproval)).all()
    proposals = session.exec(select(MemoryProposal)).all()
    status_counts = Counter(run.status for run in runs)
    blocked_reasons = Counter(
        run.waiting_reason or "UNKNOWN"
        for run in runs
        if run.status.startswith("WAITING") or run.status.startswith("FAILED")
    )
    tool_usage = Counter(call.tool_name for call in tool_calls)
    tool_successes = sum(call.status == "SUCCEEDED" for call in tool_calls)
    durations = [
        (run.completed_at - run.started_at).total_seconds()
        for run in runs
        if run.completed_at is not None
    ]
    return {
        "run_count": len(runs),
        "completion_rate": status_counts["COMPLETED"] / len(runs) if runs else 0.0,
        "status_counts": dict(status_counts),
        "blocked_reasons": dict(blocked_reasons),
        "tool_call_count": len(tool_calls),
        "tool_success_rate": tool_successes / len(tool_calls) if tool_calls else 1.0,
        "tool_usage": dict(tool_usage),
        "approval_counts": dict(Counter(item.status for item in approvals)),
        "memory_proposal_counts": dict(Counter(item.status for item in proposals)),
        "total_tokens": sum(run.input_tokens + run.output_tokens for run in runs),
        "estimated_cost": sum(run.estimated_cost for run in runs),
        "average_latency_seconds": sum(durations) / len(durations)
        if durations
        else None,
    }


def agent_run_audits(session: Session) -> list[dict[str, Any]]:
    runs = session.exec(
        select(AgentRun).order_by(col(AgentRun.started_at).desc())
    ).all()
    calls_by_run: dict[uuid.UUID, list[AgentToolCall]] = defaultdict(list)
    steps_by_run: dict[uuid.UUID, list[AgentStep]] = defaultdict(list)
    for call in session.exec(select(AgentToolCall)).all():
        calls_by_run[call.run_id].append(call)
    for step in session.exec(select(AgentStep)).all():
        steps_by_run[step.run_id].append(step)
    result: list[dict[str, Any]] = []
    for run in runs:
        run_calls = calls_by_run[run.id]
        run_steps = sorted(steps_by_run[run.id], key=lambda item: item.step_no)
        result.append(
            {
                "run_id": run.id,
                "session_id": run.session_id,
                "status": run.status,
                "waiting_reason": run.waiting_reason,
                "completed_actions": [
                    call.tool_name for call in run_calls if call.status == "SUCCEEDED"
                ],
                "failed_tools": [
                    call.tool_name for call in run_calls if call.status == "FAILED"
                ],
                "last_step": run_steps[-1].event_type if run_steps else None,
                "input_tokens": run.input_tokens,
                "output_tokens": run.output_tokens,
                "estimated_cost": run.estimated_cost,
                "latency_seconds": _seconds(run.started_at, run.completed_at),
            }
        )
    return result


def experiment_dashboard(session: Session, experiment_key: str) -> dict[str, Any]:
    requests = session.exec(select(DemandRequest)).all()
    versions = session.exec(select(RequestVersion)).all()
    connections = session.exec(select(Connection)).all()
    first_version = {
        item.request_id: item
        for item in sorted(versions, key=lambda item: item.version)
        if item.version == 1
    }
    by_request: dict[uuid.UUID, list[Connection]] = defaultdict(list)
    for connection in connections:
        by_request[connection.request_id].append(connection)

    def cohort(source: str) -> dict[str, Any]:
        rows = [
            request
            for request in requests
            if (
                first_version.get(request.id)
                and first_version[request.id].change_type.startswith("AGENT")
            )
            == (source == "AGENT")
        ]
        published = [
            item
            for item in rows
            if item.confirmed_at is not None or item.status == "OPEN"
        ]
        valid = [
            item
            for item in rows
            if any(conn.status == "ACCEPTED" for conn in by_request[item.id])
        ]
        publish_times = [
            value
            for item in published
            if (value := _seconds(item.created_at, item.confirmed_at)) is not None
        ]
        connection_times = [
            _seconds(
                item.created_at,
                min(
                    conn.updated_at
                    for conn in by_request[item.id]
                    if conn.status == "ACCEPTED"
                ),
            )
            for item in valid
        ]
        return {
            "request_count": len(rows),
            "publish_completion_rate": len(published) / len(rows) if rows else 0.0,
            "valid_connection_rate": len(valid) / len(rows) if rows else 0.0,
            "average_seconds_to_publish": sum(publish_times) / len(publish_times)
            if publish_times
            else None,
            "average_seconds_to_valid_connection": sum(
                value for value in connection_times if value is not None
            )
            / len(connection_times)
            if connection_times
            else None,
        }

    return {
        "experiment_key": experiment_key,
        "agent": cohort("AGENT"),
        "form": cohort("FORM"),
    }


def ranking_experiment_dashboard(session: Session) -> dict[str, Any]:
    runs = session.exec(select(MatchRun)).all()
    events = session.exec(
        select(InteractionEvent).where(
            col(InteractionEvent.event_type).in_(
                ["INVITATION_SENT", "INVITATION_ACCEPTED", "OUTCOME_REPORTED"]
            )
        )
    ).all()
    events_by_run: dict[uuid.UUID, list[InteractionEvent]] = defaultdict(list)
    for event in events:
        if event.match_run_id:
            events_by_run[event.match_run_id].append(event)
    grouped: dict[str, list[MatchRun]] = defaultdict(list)
    for run in runs:
        variant = str(run.config_snapshot.get("ranking_variant", "RULES"))
        grouped[variant].append(run)
    variants: dict[str, Any] = {}
    for variant, selected in grouped.items():
        count = len(selected)
        invitations = 0
        acceptances = 0
        valuable_outcomes = 0
        for run in selected:
            run_events = events_by_run[run.id]
            invitations += int(
                any(event.event_type == "INVITATION_SENT" for event in run_events)
            )
            acceptances += int(
                any(event.event_type == "INVITATION_ACCEPTED" for event in run_events)
            )
            valuable_outcomes += int(
                any(
                    event.event_type == "OUTCOME_REPORTED"
                    and str(event.payload.get("outcome", "")).upper()
                    in {"SUCCESS", "PARTIAL", "VALUABLE"}
                    for event in run_events
                )
            )
        variants[variant] = {
            "run_count": count,
            "candidate_rate": sum(run.candidate_count > 0 for run in selected) / count,
            "average_candidate_count": sum(run.candidate_count for run in selected)
            / count,
            "invitation_rate": invitations / count,
            "acceptance_rate": acceptances / count,
            "valuable_outcome_rate": valuable_outcomes / count,
            "fallback_count": sum(
                bool(run.config_snapshot.get("ranking_model_error")) for run in selected
            ),
        }
    return {"variants": variants}
