from collections import Counter
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, select

from app.agent.models import (
    Connection,
    DemandRequest,
    InteractionEvent,
    JudgmentSet,
    OfflineEvaluationRun,
)
from app.analytics.evaluation import compare_rankings
from app.analytics.schemas import (
    AgentDashboard,
    AgentRunAudit,
    AssignmentPublic,
    EvaluationCreate,
    EvaluationPublic,
    ExperimentDashboard,
    FunnelDashboard,
    JudgmentSetCreate,
    JudgmentSetPublic,
    RankingExperimentDashboard,
)
from app.analytics.service import (
    agent_dashboard,
    agent_run_audits,
    assign_experiment,
    experiment_dashboard,
    matching_funnel,
    ranking_experiment_dashboard,
    stable_hash,
)
from app.api.deps import CurrentUser, SessionDep
from app.community.models import CommunityInvite, CommunityInviteRedemption

router = APIRouter(prefix="/analytics", tags=["analytics"])


def require_admin(current_user: CurrentUser) -> None:
    if not current_user.is_superuser:
        raise HTTPException(status_code=403, detail="Administrator access required")


@router.get("/dashboards/invite-sources")
def invite_source_funnel(session: SessionDep, current_user: CurrentUser) -> dict[str, dict[str, int]]:
    require_admin(current_user)
    invites = {item.id: item for item in session.exec(select(CommunityInvite)).all()}
    result: dict[str, Counter[str]] = {}
    for item in invites.values():
        result.setdefault(item.source, Counter())["invites"] += 1
    memberships = session.exec(select(CommunityInviteRedemption)).all()
    requests = session.exec(select(DemandRequest)).all()
    connections = session.exec(select(Connection)).all()
    successful_connection_ids = {
        event.connection_id
        for event in session.exec(select(InteractionEvent).where(InteractionEvent.event_type == "OUTCOME_REPORTED")).all()
        if event.payload.get("outcome") in {"SUCCESS", "PARTIAL"}
    }
    for redemption in memberships:
        invite = invites.get(redemption.invite_id)
        if invite is None:
            continue
        counts = result.setdefault(invite.source, Counter())
        counts["joined"] += 1
        user_requests = [r for r in requests if r.owner_id == redemption.user_id and r.community_id == redemption.community_id and r.created_at >= redemption.redeemed_at]
        counts["searchers"] += int(bool(user_requests))
        request_ids = {r.id for r in user_requests}
        user_connections = [c for c in connections if c.request_id in request_ids]
        counts["invitations_sent"] += len(user_connections)
        counts["accepted"] += sum(c.status == "ACCEPTED" for c in user_connections)
        counts["valuable_outcomes"] += sum(c.id in successful_connection_ids for c in user_connections)
    return {source: dict(counts) for source, counts in result.items()}


@router.post("/judgment-sets", response_model=JudgmentSetPublic, status_code=201)
def create_judgment_set(
    payload: JudgmentSetCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    cases = [item.model_dump(mode="json") for item in payload.cases]
    existing = session.exec(
        select(JudgmentSet).where(JudgmentSet.version == payload.version)
    ).first()
    if existing:
        raise HTTPException(status_code=409, detail="Judgment set version exists")
    judgment_set = JudgmentSet(
        version=payload.version,
        cases=cases,
        content_hash=stable_hash(cases),
        created_by=current_user.id,
    )
    session.add(judgment_set)
    session.commit()
    session.refresh(judgment_set)
    return judgment_set


@router.get("/judgment-sets", response_model=list[JudgmentSetPublic])
def list_judgment_sets(session: SessionDep, current_user: CurrentUser) -> Any:
    require_admin(current_user)
    return session.exec(
        select(JudgmentSet).order_by(col(JudgmentSet.created_at).desc())
    ).all()


@router.post("/offline-evaluations", response_model=EvaluationPublic, status_code=201)
def create_offline_evaluation(
    payload: EvaluationCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    judgment_set = session.get(JudgmentSet, payload.judgment_set_id)
    if not judgment_set or judgment_set.status != "FROZEN":
        raise HTTPException(status_code=404, detail="Frozen judgment set not found")
    expected = {str(case["query_id"]) for case in judgment_set.cases}
    if not expected.issubset(payload.baseline_rankings) or not expected.issubset(
        payload.candidate_rankings
    ):
        raise HTTPException(status_code=422, detail="Rankings must cover every case")
    baseline, candidate, slices, passed = compare_rankings(
        judgment_set.cases,
        payload.baseline_rankings,
        payload.candidate_rankings,
    )
    evaluation = OfflineEvaluationRun(
        judgment_set_id=judgment_set.id,
        algorithm_version=payload.algorithm_version,
        baseline_version=payload.baseline_version,
        config_hash=stable_hash(payload.config),
        baseline_metrics=baseline,
        candidate_metrics=candidate,
        slice_metrics=slices,
        passed=passed,
        created_by=current_user.id,
    )
    session.add(evaluation)
    session.commit()
    session.refresh(evaluation)
    return evaluation


@router.get("/offline-evaluations", response_model=list[EvaluationPublic])
def list_offline_evaluations(session: SessionDep, current_user: CurrentUser) -> Any:
    require_admin(current_user)
    return session.exec(
        select(OfflineEvaluationRun).order_by(
            col(OfflineEvaluationRun.created_at).desc()
        )
    ).all()


@router.get("/dashboards/matching-funnel", response_model=FunnelDashboard)
def get_matching_funnel(session: SessionDep, current_user: CurrentUser) -> Any:
    require_admin(current_user)
    return matching_funnel(session)


@router.get("/dashboards/agent", response_model=AgentDashboard)
def get_agent_dashboard(session: SessionDep, current_user: CurrentUser) -> Any:
    require_admin(current_user)
    return agent_dashboard(session)


@router.get("/dashboards/agent/runs", response_model=list[AgentRunAudit])
def get_agent_run_audits(session: SessionDep, current_user: CurrentUser) -> Any:
    require_admin(current_user)
    return agent_run_audits(session)


@router.get(
    "/dashboards/ranking-experiment", response_model=RankingExperimentDashboard
)
def get_ranking_experiment_dashboard(
    session: SessionDep, current_user: CurrentUser
) -> Any:
    require_admin(current_user)
    return ranking_experiment_dashboard(session)


@router.get(
    "/dashboards/experiments/{experiment_key}", response_model=ExperimentDashboard
)
def get_experiment_dashboard(
    experiment_key: str,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    return experiment_dashboard(session, experiment_key)


@router.post(
    "/experiments/{experiment_key}/assignment", response_model=AssignmentPublic
)
def get_or_create_assignment(
    experiment_key: str,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    if len(experiment_key) > 64:
        raise HTTPException(status_code=422, detail="Experiment key is too long")
    return assign_experiment(
        session, user_id=current_user.id, experiment_key=experiment_key
    )
