from typing import Literal

from pydantic import BaseModel, Field


class InfrastructureEvidence(BaseModel):
    requires_e2ee: bool = False
    requires_federation: bool = False
    requires_complete_multi_device_sync: bool = False
    requires_mature_push: bool = False
    messaging_engineering_hours_per_week: float = Field(default=0, ge=0)

    search_p95_ms: float | None = Field(default=None, ge=0)
    search_slo_ms: float = Field(default=1000, gt=0)
    postgres_indexes_tuned: bool = False
    target_load_verified: bool = False

    authorization_service_count: int = Field(default=1, ge=1)
    organization_hierarchy_levels: int = Field(default=1, ge=1)
    authorization_consistency_incidents_30d: int = Field(default=0, ge=0)

    training_instance_count: int = Field(default=1, ge=1)
    shared_model_artifacts_required: bool = False
    offsite_backup_required: bool = False

    worker_saturation_minutes_24h: int = Field(default=0, ge=0)
    release_isolation_incidents_30d: int = Field(default=0, ge=0)
    vertical_scaling_exhausted: bool = False


class UpgradeGateDecision(BaseModel):
    upgrade: Literal[
        "MATRIX",
        "OPENSEARCH",
        "OPENFGA",
        "REMOTE_MLFLOW_OBJECT_STORAGE",
        "INDEPENDENT_SERVICE",
    ]
    status: Literal["HOLD", "REVIEW_TRIGGERED"]
    reason_codes: list[str]
    automatic_change: bool = False
    next_action: str


class InfrastructureAssessment(BaseModel):
    decisions: list[UpgradeGateDecision]
    principle: str = "No infrastructure is introduced automatically; a triggered gate starts an ADR and load/security review."


def assess_infrastructure(
    evidence: InfrastructureEvidence,
) -> InfrastructureAssessment:
    decisions: list[UpgradeGateDecision] = []

    matrix_reasons: list[str] = []
    if evidence.requires_e2ee:
        matrix_reasons.append("E2EE_REQUIRED")
    if evidence.requires_federation:
        matrix_reasons.append("FEDERATION_REQUIRED")
    if evidence.requires_complete_multi_device_sync:
        matrix_reasons.append("MULTI_DEVICE_SYNC_REQUIRED")
    if evidence.requires_mature_push:
        matrix_reasons.append("MATURE_PUSH_REQUIRED")
    if evidence.messaging_engineering_hours_per_week >= 16:
        matrix_reasons.append("MESSAGING_MAINTENANCE_HIGH")
    decisions.append(
        _decision(
            "MATRIX",
            matrix_reasons,
            "Draft a Matrix/Synapse ADR and prove migration/reconciliation behavior.",
        )
    )

    search_reasons: list[str] = []
    if (
        evidence.search_p95_ms is not None
        and evidence.search_p95_ms > evidence.search_slo_ms
        and evidence.postgres_indexes_tuned
        and evidence.target_load_verified
    ):
        search_reasons.append("POSTGRES_MISSES_SEARCH_SLO_AFTER_TUNING")
    decisions.append(
        _decision(
            "OPENSEARCH",
            search_reasons,
            "Capture query plans and benchmark an OpenSearch proof of concept against PostgreSQL.",
        )
    )

    auth_reasons: list[str] = []
    if evidence.authorization_service_count >= 3:
        auth_reasons.append("AUTHORIZATION_SPANS_SERVICES")
    if evidence.organization_hierarchy_levels >= 4:
        auth_reasons.append("ORGANIZATION_HIERARCHY_COMPLEX")
    if evidence.authorization_consistency_incidents_30d >= 2:
        auth_reasons.append("POLICY_CONSISTENCY_INCIDENTS")
    decisions.append(
        _decision(
            "OPENFGA",
            auth_reasons,
            "Model current policy tuples and compare OpenFGA checks with the local policy oracle.",
        )
    )

    ml_reasons: list[str] = []
    if (
        evidence.training_instance_count >= 2
        and evidence.shared_model_artifacts_required
    ):
        ml_reasons.append("MULTI_INSTANCE_SHARED_ARTIFACTS")
    if evidence.offsite_backup_required:
        ml_reasons.append("OFFSITE_MODEL_BACKUP_REQUIRED")
    decisions.append(
        _decision(
            "REMOTE_MLFLOW_OBJECT_STORAGE",
            ml_reasons,
            "Select remote tracking and versioned object storage with restore drills.",
        )
    )

    service_reasons: list[str] = []
    if (
        evidence.worker_saturation_minutes_24h >= 60
        and evidence.vertical_scaling_exhausted
    ):
        service_reasons.append("WORKER_SATURATION_AFTER_SCALING")
    if evidence.release_isolation_incidents_30d >= 2:
        service_reasons.append("RELEASE_ISOLATION_REQUIRED")
    decisions.append(
        _decision(
            "INDEPENDENT_SERVICE",
            service_reasons,
            "Identify the measured bottleneck and extract only that bounded module.",
        )
    )
    return InfrastructureAssessment(decisions=decisions)


def _decision(
    upgrade: Literal[
        "MATRIX",
        "OPENSEARCH",
        "OPENFGA",
        "REMOTE_MLFLOW_OBJECT_STORAGE",
        "INDEPENDENT_SERVICE",
    ],
    reasons: list[str],
    next_action: str,
) -> UpgradeGateDecision:
    return UpgradeGateDecision(
        upgrade=upgrade,
        status="REVIEW_TRIGGERED" if reasons else "HOLD",
        reason_codes=reasons or ["NO_VERIFIED_TRIGGER"],
        automatic_change=False,
        next_action=(
            next_action
            if reasons
            else "Keep the current mature stack and continue collecting measurements."
        ),
    )
