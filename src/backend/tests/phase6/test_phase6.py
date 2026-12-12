import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.agent.models import (
    RankingDeploymentEvent,
    RankingModelVersion,
    RankingTrainingDataset,
)
from app.core.config import settings
from app.learning.features import (
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    feature_record,
    feature_schema_hash,
    feature_vector,
)
from app.learning.inference import select_ranking_strategy
from app.models import User
from tests.marketplace.test_marketplace import (
    create_offer,
    create_open_request,
    new_user,
    run_match,
)


def _features(value: float) -> dict[str, float]:
    return {
        "required_tag_ratio": value,
        "optional_tag_ratio": value,
        "keyword_ratio": value,
        "freshness": 1.0,
        "exposure_penalty": 0.0,
        "semantic_forward": value,
        "rrf": value,
        "reranker_missing": 0.0,
    }


def _training_rows() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for query_index in range(10):
        request_id = uuid.uuid4()
        for candidate_index, value in enumerate((0.0, 0.5, 1.0)):
            rows.append(
                {
                    "request_id": str(request_id),
                    "match_run_id": str(uuid.uuid4()),
                    "candidate_id": str(uuid.uuid4()),
                    "offer_id": f"offer-{query_index}-{candidate_index}",
                    "candidate_owner_id": str(uuid.uuid5(uuid.NAMESPACE_DNS, f"owner-{candidate_index}")),
                    "event_time": (base + timedelta(days=query_index)).isoformat(),
                    "request_type": "TALENT" if query_index % 2 else "PROJECT",
                    "circle": "PUBLIC",
                    "position": candidate_index + 1,
                    "label": candidate_index * 2,
                    "weight": 1.0,
                    "features": _features(value),
                    "baseline_score": 1.0 - value,
                    "baseline_rank": candidate_index + 1,
                }
            )
    return rows


def test_online_offline_feature_schema_is_exact() -> None:
    raw: dict[str, Any] = {**_features(0.4), "online_only_debug": "ignored"}
    record = feature_record(raw)
    assert tuple(record) == FEATURE_NAMES
    assert feature_vector(raw) == [record[name] for name in FEATURE_NAMES]
    assert feature_schema_hash() == feature_schema_hash()


def test_training_dataset_uses_only_exposed_rows_and_grades_invitation(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
) -> None:
    _, requester = new_user(client, db)
    _, first_owner = new_user(client, db)
    _, second_owner = new_user(client, db)
    create_offer(client, first_owner, title="Phase 6 Flutter A")
    create_offer(client, second_owner, title="Phase 6 Flutter B")
    request = create_open_request(client, requester)
    run, candidates = run_match(client, requester, str(request["id"]))
    assert len(candidates) >= 2
    exposed = candidates[:2]
    response = client.post(
        f"/api/v1/match-runs/{run['id']}/exposures",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "items": [
                {"candidate_id": item["candidate_id"], "position": index}
                for index, item in enumerate(exposed, 1)
            ]
        },
    )
    assert response.status_code == 200, response.text
    invited = client.post(
        "/api/v1/connections",
        headers={**requester, "Idempotency-Key": str(uuid.uuid4())},
        json={
            "request_id": request["id"],
            "match_run_id": run["id"],
            "candidate_id": exposed[0]["candidate_id"],
            "initial_message": "阶段六训练标签",
        },
    )
    assert invited.status_code == 201, invited.text
    created = client.post(
        "/api/v1/learning/training-datasets",
        headers=superuser_token_headers,
        json={
            "version": f"events-{uuid.uuid4()}",
            "cutoff_at": (datetime.now(UTC) + timedelta(seconds=1)).isoformat(),
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["row_count"] >= 2
    assert created.json()["positive_count"] >= 1
    dataset = db.get(RankingTrainingDataset, uuid.UUID(created.json()["id"]))
    assert dataset is not None
    selected = [row for row in dataset.rows if row["match_run_id"] == run["id"]]
    assert sorted(int(row["label"]) for row in selected) == [1, 2]
    assert all(tuple(row["features"]) == FEATURE_NAMES for row in selected)


def test_lambdarank_mlflow_gate_canary_and_one_click_rules_rollback(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    monkeypatch.setattr(settings, "RANKING_MODEL_DIR", str(tmp_path / "models"))
    monkeypatch.setattr(
        settings, "MLFLOW_TRACKING_URI", f"sqlite:///{tmp_path / 'mlflow.db'}"
    )
    monkeypatch.setattr(settings, "MLFLOW_REGISTRY_URI", None)
    superuser = db.exec(select(User).where(User.is_superuser)).first()
    assert superuser is not None
    rows = _training_rows()
    raw = __import__("json").dumps(rows, sort_keys=True, separators=(",", ":"))
    dataset = RankingTrainingDataset(
        version=f"synthetic-{uuid.uuid4()}",
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        feature_schema_hash=feature_schema_hash(),
        content_hash=hashlib.sha256(raw.encode()).hexdigest(),
        cutoff_at=datetime.now(UTC),
        row_count=len(rows),
        query_count=10,
        positive_count=20,
        rows=rows,
        created_by=superuser.id,
    )
    db.add(dataset)
    db.commit()
    db.refresh(dataset)
    trained = client.post(
        "/api/v1/learning/models:train",
        headers=superuser_token_headers,
        json={"dataset_id": str(dataset.id), "version": f"ltr-{uuid.uuid4()}"},
    )
    assert trained.status_code == 201, trained.text
    model_payload = trained.json()
    assert model_payload["gate_status"] == "PASSED"
    assert model_payload["mlflow_run_id"]
    assert model_payload["mlflow_model_version"]
    model = db.get(RankingModelVersion, uuid.UUID(model_payload["id"]))
    assert model is not None
    assert Path(model.artifact_uri).is_file()

    deployed = client.post(
        f"/api/v1/learning/models/{model.id}:deploy",
        headers=superuser_token_headers,
        json={
            "traffic_percentage": 100,
            "expected_version": None,
            "reason": "通过离线门禁后进行小流量验证",
        },
    )
    assert deployed.status_code == 200, deployed.text
    deployment = deployed.json()
    assert deployment["mode"] == "MODEL"
    assert deployment["traffic_percentage"] == 100
    db.expire_all()
    decision = select_ranking_strategy(db, uuid.uuid4())
    assert decision.use_model is True
    assert decision.model is not None and decision.model.id == model.id
    _, online_requester = new_user(client, db)
    _, online_owner_a = new_user(client, db)
    _, online_owner_b = new_user(client, db)
    create_offer(client, online_owner_a, title="LTR online Flutter A")
    create_offer(client, online_owner_b, title="LTR online Flutter B")
    online_request = create_open_request(client, online_requester)
    online_run, online_candidates = run_match(
        client, online_requester, str(online_request["id"])
    )
    assert str(online_run["algorithm_version"]).startswith("lambdarank:")
    assert online_candidates

    rolled_back = client.post(
        "/api/v1/learning/deployments/rules:rollback",
        headers=superuser_token_headers,
        json={
            "expected_version": deployment["version"],
            "reason": "自动化回滚演练",
        },
    )
    assert rolled_back.status_code == 200, rolled_back.text
    assert rolled_back.json()["mode"] == "RULES"
    assert rolled_back.json()["active_model_id"] is None
    db.expire_all()
    assert select_ranking_strategy(db, uuid.uuid4()).use_model is False
    rules_run, _ = run_match(client, online_requester, str(online_request["id"]))
    assert rules_run["algorithm_version"] == "hybrid-rrf-mmr-v3.0.0"
    experiment = client.get(
        "/api/v1/analytics/dashboards/ranking-experiment",
        headers=superuser_token_headers,
    )
    assert experiment.status_code == 200, experiment.text
    assert experiment.json()["variants"]["MODEL_TREATMENT"]["run_count"] >= 1
    assert experiment.json()["variants"]["RULES"]["run_count"] >= 1
    events = db.exec(select(RankingDeploymentEvent)).all()
    assert [event.action for event in events] == ["DEPLOY", "ROLLBACK_TO_RULES"]


def test_failed_metric_gate_cannot_deploy(
    client: TestClient,
    db: Session,
    superuser_token_headers: dict[str, str],
    tmp_path: Path,
) -> None:
    superuser = db.exec(select(User).where(User.is_superuser)).first()
    dataset = db.exec(select(RankingTrainingDataset)).first()
    assert superuser is not None
    if dataset is None:
        rows = _training_rows()
        raw = __import__("json").dumps(rows, sort_keys=True, separators=(",", ":"))
        dataset = RankingTrainingDataset(
            version=f"gate-{uuid.uuid4()}",
            feature_schema_version=FEATURE_SCHEMA_VERSION,
            feature_schema_hash=feature_schema_hash(),
            content_hash=hashlib.sha256(raw.encode()).hexdigest(),
            cutoff_at=datetime.now(UTC),
            row_count=len(rows),
            query_count=10,
            positive_count=20,
            rows=rows,
            created_by=superuser.id,
        )
        db.add(dataset)
        db.commit()
        db.refresh(dataset)
    artifact = tmp_path / "rejected.txt"
    artifact.write_text("rejected", encoding="utf-8")
    rejected = RankingModelVersion(
        version=f"rejected-{uuid.uuid4()}",
        training_dataset_id=dataset.id,
        feature_schema_version=FEATURE_SCHEMA_VERSION,
        feature_schema_hash=feature_schema_hash(),
        artifact_uri=str(artifact),
        artifact_hash=hashlib.sha256(artifact.read_bytes()).hexdigest(),
        mlflow_run_id=str(uuid.uuid4()),
        parameters={},
        metrics={"model_ndcg_at_10": 0.1, "baseline_ndcg_at_10": 0.9},
        slice_metrics={},
        gate_status="FAILED",
        status="REJECTED",
        created_by=superuser.id,
    )
    db.add(rejected)
    db.commit()
    response = client.post(
        f"/api/v1/learning/models/{rejected.id}:deploy",
        headers=superuser_token_headers,
        json={
            "traffic_percentage": 5,
            "expected_version": None,
            "reason": "should fail",
        },
    )
    assert response.status_code == 409
    assert response.json()["code"] == "RANKING_MODEL_GATE_FAILED"
