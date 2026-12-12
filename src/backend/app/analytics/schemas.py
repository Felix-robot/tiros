from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class JudgmentCase(BaseModel):
    query_id: str = Field(min_length=1, max_length=128)
    request_type: str = Field(default="OTHER", max_length=64)
    circle: str = Field(default="NONE", max_length=128)
    relevance: dict[str, int]


class JudgmentSetCreate(BaseModel):
    version: str = Field(min_length=1, max_length=64)
    cases: list[JudgmentCase] = Field(min_length=1, max_length=10_000)


class JudgmentSetPublic(BaseModel):
    id: UUID
    version: str
    status: str
    cases: list[dict[str, Any]]
    content_hash: str
    created_at: datetime


class EvaluationCreate(BaseModel):
    judgment_set_id: UUID
    algorithm_version: str = Field(min_length=1, max_length=64)
    baseline_version: str = Field(min_length=1, max_length=64)
    config: dict[str, Any]
    baseline_rankings: dict[str, list[str]]
    candidate_rankings: dict[str, list[str]]


class EvaluationPublic(BaseModel):
    id: UUID
    judgment_set_id: UUID
    algorithm_version: str
    baseline_version: str
    config_hash: str
    baseline_metrics: dict[str, Any]
    candidate_metrics: dict[str, Any]
    slice_metrics: dict[str, Any]
    passed: bool
    created_at: datetime


class ExposureItem(BaseModel):
    candidate_id: UUID
    position: int = Field(ge=1, le=1000)


class ExposureCreate(BaseModel):
    items: list[ExposureItem] = Field(min_length=1, max_length=100)


class FunnelDashboard(BaseModel):
    request_count: int
    requests_with_candidates: int
    connection_count: int
    valid_connection_count: int
    average_seconds_to_first_candidate: float | None
    average_seconds_to_valid_connection: float | None
    failure_reasons: dict[str, int]
    by_circle: dict[str, dict[str, int]]
    by_request_type: dict[str, dict[str, int]]


class AgentDashboard(BaseModel):
    run_count: int
    completion_rate: float
    status_counts: dict[str, int]
    blocked_reasons: dict[str, int]
    tool_call_count: int
    tool_success_rate: float
    tool_usage: dict[str, int]
    approval_counts: dict[str, int]
    memory_proposal_counts: dict[str, int]
    total_tokens: int
    estimated_cost: float
    average_latency_seconds: float | None


class AgentRunAudit(BaseModel):
    run_id: UUID
    session_id: UUID
    status: str
    waiting_reason: str | None
    completed_actions: list[str]
    failed_tools: list[str]
    last_step: str | None
    input_tokens: int
    output_tokens: int
    estimated_cost: float
    latency_seconds: float | None


class CohortMetric(BaseModel):
    request_count: int
    publish_completion_rate: float
    valid_connection_rate: float
    average_seconds_to_publish: float | None
    average_seconds_to_valid_connection: float | None


class ExperimentDashboard(BaseModel):
    experiment_key: str
    agent: CohortMetric
    form: CohortMetric


class RankingVariantMetrics(BaseModel):
    run_count: int
    candidate_rate: float
    average_candidate_count: float
    invitation_rate: float
    acceptance_rate: float
    valuable_outcome_rate: float
    fallback_count: int


class RankingExperimentDashboard(BaseModel):
    variants: dict[str, RankingVariantMetrics]


class AssignmentPublic(BaseModel):
    experiment_key: str
    variant: Literal["AGENT", "FORM"]
    assigned_at: datetime
