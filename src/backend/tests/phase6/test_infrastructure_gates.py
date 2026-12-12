from fastapi.testclient import TestClient

from app.ops.infrastructure_gates import (
    InfrastructureEvidence,
    assess_infrastructure,
)


def test_unverified_needs_hold_current_stack() -> None:
    assessment = assess_infrastructure(
        InfrastructureEvidence(
            search_p95_ms=1500,
            search_slo_ms=1000,
            postgres_indexes_tuned=False,
            target_load_verified=False,
        )
    )
    assert all(item.status == "HOLD" for item in assessment.decisions)
    assert all(item.automatic_change is False for item in assessment.decisions)


def test_each_measured_gate_only_starts_review() -> None:
    assessment = assess_infrastructure(
        InfrastructureEvidence(
            requires_e2ee=True,
            search_p95_ms=1501,
            search_slo_ms=1000,
            postgres_indexes_tuned=True,
            target_load_verified=True,
            authorization_service_count=3,
            training_instance_count=2,
            shared_model_artifacts_required=True,
            worker_saturation_minutes_24h=61,
            vertical_scaling_exhausted=True,
        )
    )
    decisions = {item.upgrade: item for item in assessment.decisions}
    assert set(decisions) == {
        "MATRIX",
        "OPENSEARCH",
        "OPENFGA",
        "REMOTE_MLFLOW_OBJECT_STORAGE",
        "INDEPENDENT_SERVICE",
    }
    assert all(item.status == "REVIEW_TRIGGERED" for item in decisions.values())
    assert all(item.automatic_change is False for item in decisions.values())
    assert decisions["OPENSEARCH"].reason_codes == [
        "POSTGRES_MISSES_SEARCH_SLO_AFTER_TUNING"
    ]


def test_assessment_endpoint_is_superuser_only(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    superuser_token_headers: dict[str, str],
) -> None:
    denied = client.post(
        "/api/v1/ops/infrastructure-assessment",
        headers=normal_user_token_headers,
        json={},
    )
    assert denied.status_code == 403
    allowed = client.post(
        "/api/v1/ops/infrastructure-assessment",
        headers=superuser_token_headers,
        json={
            "requires_federation": True,
            "offsite_backup_required": True,
        },
    )
    assert allowed.status_code == 200
    triggered = {
        item["upgrade"]
        for item in allowed.json()["decisions"]
        if item["status"] == "REVIEW_TRIGGERED"
    }
    assert triggered == {"MATRIX", "REMOTE_MLFLOW_OBJECT_STORAGE"}
