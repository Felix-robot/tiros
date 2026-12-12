from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.json_limits import ClientJson


class TrainingDatasetCreate(BaseModel):
    version: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    cutoff_at: datetime


class TrainingDatasetPublic(BaseModel):
    id: UUID
    version: str
    feature_schema_version: str
    feature_schema_hash: str
    content_hash: str
    cutoff_at: datetime
    row_count: int
    query_count: int
    positive_count: int
    created_by: UUID
    created_at: datetime


class ModelTrainRequest(BaseModel):
    dataset_id: UUID
    version: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")
    parameters: ClientJson = Field(default_factory=dict)


class RankingModelPublic(BaseModel):
    id: UUID
    version: str
    training_dataset_id: UUID
    feature_schema_version: str
    feature_schema_hash: str
    artifact_hash: str
    mlflow_run_id: str
    mlflow_model_version: str | None
    parameters: dict[str, Any]
    metrics: dict[str, Any]
    slice_metrics: dict[str, Any]
    gate_status: str
    status: str
    created_by: UUID
    created_at: datetime


class ModelDeployRequest(BaseModel):
    traffic_percentage: int = Field(ge=1, le=100)
    expected_version: int | None = Field(default=None, ge=0)
    reason: str = Field(min_length=1, max_length=500)


class RulesRollbackRequest(BaseModel):
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=500)


class RankingDeploymentPublic(BaseModel):
    id: UUID
    environment: str
    mode: str
    active_model_id: UUID | None
    traffic_percentage: int
    version: int
    updated_by: UUID
    updated_at: datetime


class RankingDeploymentEventPublic(BaseModel):
    id: UUID
    deployment_id: UUID
    action: str
    from_state: dict[str, Any]
    to_state: dict[str, Any]
    reason: str
    actor_id: UUID
    created_at: datetime
