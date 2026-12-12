import uuid
from datetime import datetime
from typing import Any

from sqlmodel import Session, col, select

from app.agent.models import (
    RankingDeployment,
    RankingDeploymentEvent,
    RankingModelVersion,
    RankingTrainingDataset,
    utc_now,
)
from app.core.config import settings
from app.learning.dataset import rows_hash, training_rows
from app.learning.features import FEATURE_SCHEMA_VERSION, feature_schema_hash
from app.learning.training import TrainingResult, train_lambdarank


class LearningError(ValueError):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def create_training_dataset(
    session: Session,
    *,
    version: str,
    cutoff_at: datetime,
    created_by: uuid.UUID,
) -> RankingTrainingDataset:
    existing = session.exec(
        select(RankingTrainingDataset).where(RankingTrainingDataset.version == version)
    ).first()
    if existing:
        raise LearningError("TRAINING_DATASET_EXISTS", "Training dataset version exists", 409)
    try:
        rows = training_rows(session, cutoff_at=cutoff_at)
    except ValueError as exc:
        raise LearningError("FEATURE_SCHEMA_INCOMPATIBLE", str(exc), 409) from exc
    digest = rows_hash(rows)
    duplicate = session.exec(
        select(RankingTrainingDataset).where(RankingTrainingDataset.content_hash == digest)
    ).first()
    if duplicate:
        raise LearningError(
            "TRAINING_DATASET_DUPLICATE",
            f"Same training snapshot already exists as {duplicate.version}",
            409,
        )
    dataset = RankingTrainingDataset(
        version=version,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        feature_schema_hash=feature_schema_hash(),
        content_hash=digest,
        cutoff_at=cutoff_at,
        row_count=len(rows),
        query_count=len({str(row["request_id"]) for row in rows}),
        positive_count=sum(int(row["label"]) >= 2 for row in rows),
        rows=rows,
        created_by=created_by,
    )
    session.add(dataset)
    session.commit()
    session.refresh(dataset)
    return dataset


def train_model(
    session: Session,
    *,
    dataset_id: uuid.UUID,
    version: str,
    created_by: uuid.UUID,
    parameters: dict[str, Any] | None = None,
) -> RankingModelVersion:
    if session.exec(
        select(RankingModelVersion).where(RankingModelVersion.version == version)
    ).first():
        raise LearningError("RANKING_MODEL_EXISTS", "Ranking model version exists", 409)
    dataset = session.get(RankingTrainingDataset, dataset_id)
    if not dataset:
        raise LearningError("TRAINING_DATASET_NOT_FOUND", "Training dataset not found", 404)
    if dataset.feature_schema_hash != feature_schema_hash():
        raise LearningError(
            "FEATURE_SCHEMA_INCOMPATIBLE", "Training feature schema is no longer current", 409
        )
    try:
        result: TrainingResult = train_lambdarank(
            rows=dataset.rows,
            model_version=version,
            dataset_hash=dataset.content_hash,
            feature_schema_version=dataset.feature_schema_version,
            feature_schema_hash=dataset.feature_schema_hash,
            model_root=settings.RANKING_MODEL_DIR,
            tracking_uri=settings.MLFLOW_TRACKING_URI,
            registry_uri=settings.MLFLOW_REGISTRY_URI,
            experiment_name=settings.MLFLOW_EXPERIMENT_NAME,
            registered_model_name=settings.MLFLOW_MODEL_NAME,
            overrides=parameters,
        )
    except ValueError as exc:
        raise LearningError("MODEL_TRAINING_REJECTED", str(exc), 422) from exc
    model = RankingModelVersion(
        version=version,
        training_dataset_id=dataset.id,
        feature_schema_version=dataset.feature_schema_version,
        feature_schema_hash=dataset.feature_schema_hash,
        artifact_uri=result.artifact_uri,
        artifact_hash=result.artifact_hash,
        mlflow_run_id=result.mlflow_run_id,
        mlflow_model_version=result.mlflow_model_version,
        parameters=result.parameters,
        metrics=result.metrics,
        slice_metrics=result.slice_metrics,
        gate_status="PASSED" if result.gate_passed else "FAILED",
        status="STAGED" if result.gate_passed else "REJECTED",
        created_by=created_by,
    )
    session.add(model)
    session.commit()
    session.refresh(model)
    return model


def _state(deployment: RankingDeployment) -> dict[str, Any]:
    return {
        "mode": deployment.mode,
        "active_model_id": str(deployment.active_model_id)
        if deployment.active_model_id
        else None,
        "traffic_percentage": deployment.traffic_percentage,
        "version": deployment.version,
    }


def current_deployment(session: Session) -> RankingDeployment | None:
    return session.exec(
        select(RankingDeployment).where(RankingDeployment.environment == "production")
    ).first()


def deploy_model(
    session: Session,
    *,
    model_id: uuid.UUID,
    traffic_percentage: int,
    expected_version: int | None,
    actor_id: uuid.UUID,
    reason: str,
) -> RankingDeployment:
    model = session.get(RankingModelVersion, model_id)
    if not model:
        raise LearningError("RANKING_MODEL_NOT_FOUND", "Ranking model not found", 404)
    if model.gate_status != "PASSED" or model.status == "REJECTED":
        raise LearningError(
            "RANKING_MODEL_GATE_FAILED", "A model that failed its metric gate cannot deploy", 409
        )
    deployment = current_deployment(session)
    if deployment is None:
        if expected_version not in {None, 0}:
            raise LearningError("DEPLOYMENT_VERSION_CONFLICT", "Deployment version changed", 409)
        deployment = RankingDeployment(updated_by=actor_id)
        session.add(deployment)
        session.flush()
        before = _state(deployment)
    else:
        if expected_version is None or deployment.version != expected_version:
            raise LearningError("DEPLOYMENT_VERSION_CONFLICT", "Deployment version changed", 409)
        before = _state(deployment)
        if deployment.active_model_id and deployment.active_model_id != model.id:
            previous = session.get(RankingModelVersion, deployment.active_model_id)
            if previous and previous.status == "ACTIVE":
                previous.status = "STAGED"
                session.add(previous)
    deployment.mode = "MODEL"
    deployment.active_model_id = model.id
    deployment.traffic_percentage = traffic_percentage
    deployment.version += 1
    deployment.updated_by = actor_id
    deployment.updated_at = utc_now()
    model.status = "ACTIVE"
    session.add(model)
    session.add(deployment)
    session.flush()
    session.add(
        RankingDeploymentEvent(
            deployment_id=deployment.id,
            action="DEPLOY",
            from_state=before,
            to_state=_state(deployment),
            reason=reason,
            actor_id=actor_id,
        )
    )
    session.commit()
    session.refresh(deployment)
    return deployment


def rollback_to_rules(
    session: Session,
    *,
    expected_version: int,
    actor_id: uuid.UUID,
    reason: str,
) -> RankingDeployment:
    deployment = current_deployment(session)
    if not deployment:
        raise LearningError("DEPLOYMENT_NOT_FOUND", "Ranking deployment not found", 404)
    if deployment.version != expected_version:
        raise LearningError("DEPLOYMENT_VERSION_CONFLICT", "Deployment version changed", 409)
    before = _state(deployment)
    if deployment.active_model_id:
        model = session.get(RankingModelVersion, deployment.active_model_id)
        if model and model.status == "ACTIVE":
            model.status = "ROLLED_BACK"
            session.add(model)
    deployment.mode = "RULES"
    deployment.active_model_id = None
    deployment.traffic_percentage = 0
    deployment.version += 1
    deployment.updated_by = actor_id
    deployment.updated_at = utc_now()
    session.add(deployment)
    session.flush()
    session.add(
        RankingDeploymentEvent(
            deployment_id=deployment.id,
            action="ROLLBACK_TO_RULES",
            from_state=before,
            to_state=_state(deployment),
            reason=reason,
            actor_id=actor_id,
        )
    )
    session.commit()
    session.refresh(deployment)
    return deployment


def deployment_events(
    session: Session, deployment_id: uuid.UUID
) -> list[RankingDeploymentEvent]:
    return list(
        session.exec(
            select(RankingDeploymentEvent)
            .where(RankingDeploymentEvent.deployment_id == deployment_id)
            .order_by(col(RankingDeploymentEvent.created_at).desc())
        ).all()
    )
