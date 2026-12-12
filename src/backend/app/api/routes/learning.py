import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlmodel import col, select

from app.agent.models import RankingModelVersion, RankingTrainingDataset
from app.api.deps import CurrentUser, SessionDep
from app.learning.schemas import (
    ModelDeployRequest,
    ModelTrainRequest,
    RankingDeploymentEventPublic,
    RankingDeploymentPublic,
    RankingModelPublic,
    RulesRollbackRequest,
    TrainingDatasetCreate,
    TrainingDatasetPublic,
)
from app.learning.service import (
    LearningError,
    create_training_dataset,
    current_deployment,
    deploy_model,
    deployment_events,
    rollback_to_rules,
    train_model,
)

router = APIRouter(prefix="/learning", tags=["learning-to-rank"])


def require_admin(current_user: CurrentUser) -> None:
    if not current_user.is_superuser:
        raise HTTPException(
            status_code=403,
            detail={"code": "ADMIN_REQUIRED", "message": "Administrator access required"},
        )


def fail(error: LearningError) -> None:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": error.message},
    )


@router.post("/training-datasets", response_model=TrainingDatasetPublic, status_code=201)
def post_training_dataset(
    payload: TrainingDatasetCreate,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    try:
        return create_training_dataset(
            session,
            version=payload.version,
            cutoff_at=payload.cutoff_at,
            created_by=current_user.id,
        )
    except LearningError as error:
        fail(error)


@router.get("/training-datasets", response_model=list[TrainingDatasetPublic])
def get_training_datasets(session: SessionDep, current_user: CurrentUser) -> Any:
    require_admin(current_user)
    return session.exec(
        select(RankingTrainingDataset).order_by(
            col(RankingTrainingDataset.created_at).desc()
        )
    ).all()


@router.post("/models:train", response_model=RankingModelPublic, status_code=201)
def post_train_model(
    payload: ModelTrainRequest,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    try:
        return train_model(
            session,
            dataset_id=payload.dataset_id,
            version=payload.version,
            parameters=payload.parameters,
            created_by=current_user.id,
        )
    except LearningError as error:
        fail(error)


@router.get("/models", response_model=list[RankingModelPublic])
def get_ranking_models(session: SessionDep, current_user: CurrentUser) -> Any:
    require_admin(current_user)
    return session.exec(
        select(RankingModelVersion).order_by(
            col(RankingModelVersion.created_at).desc()
        )
    ).all()


@router.post(
    "/models/{model_id}:deploy", response_model=RankingDeploymentPublic
)
def post_deploy_model(
    model_id: uuid.UUID,
    payload: ModelDeployRequest,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    try:
        return deploy_model(
            session,
            model_id=model_id,
            traffic_percentage=payload.traffic_percentage,
            expected_version=payload.expected_version,
            actor_id=current_user.id,
            reason=payload.reason,
        )
    except LearningError as error:
        fail(error)


@router.post("/deployments/rules:rollback", response_model=RankingDeploymentPublic)
def post_rollback_rules(
    payload: RulesRollbackRequest,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    try:
        return rollback_to_rules(
            session,
            expected_version=payload.expected_version,
            actor_id=current_user.id,
            reason=payload.reason,
        )
    except LearningError as error:
        fail(error)


@router.get("/deployments/current", response_model=RankingDeploymentPublic | None)
def get_current_deployment(session: SessionDep, current_user: CurrentUser) -> Any:
    require_admin(current_user)
    return current_deployment(session)


@router.get(
    "/deployments/{deployment_id}/events",
    response_model=list[RankingDeploymentEventPublic],
)
def get_deployment_events(
    deployment_id: uuid.UUID,
    session: SessionDep,
    current_user: CurrentUser,
) -> Any:
    require_admin(current_user)
    deployment = current_deployment(session)
    if not deployment or deployment.id != deployment_id:
        raise HTTPException(
            status_code=404,
            detail={"code": "DEPLOYMENT_NOT_FOUND", "message": "Ranking deployment not found"},
        )
    return deployment_events(session, deployment_id)
