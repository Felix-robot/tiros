import hashlib
import importlib
import json
import math
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.learning.features import FEATURE_NAMES, feature_vector


class ModelTrainingError(ValueError):
    pass


@dataclass(frozen=True)
class TrainingResult:
    artifact_uri: str
    artifact_hash: str
    parameters: dict[str, Any]
    metrics: dict[str, Any]
    slice_metrics: dict[str, Any]
    gate_passed: bool
    mlflow_run_id: str
    mlflow_model_version: str | None


def _grouped(rows: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    values: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        values[str(row["request_id"])].append(row)
    groups = list(values.values())
    return sorted(groups, key=lambda group: min(str(row["event_time"]) for row in group))


def _split(
    rows: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    groups = _grouped(rows)
    if len(groups) < 5:
        raise ModelTrainingError("At least five request groups are required for time split")
    test_count = max(1, len(groups) // 5)
    validation_count = max(1, len(groups) // 5)
    train_groups = groups[: -(test_count + validation_count)]
    validation_groups = groups[-(test_count + validation_count) : -test_count]
    test_groups = groups[-test_count:]
    if len({int(row["label"]) for group in train_groups for row in group}) < 2:
        raise ModelTrainingError("Training split requires at least two relevance labels")
    return (
        [row for group in train_groups for row in group],
        [row for group in validation_groups for row in group],
        [row for group in test_groups for row in group],
    )


def _matrix(
    rows: list[dict[str, Any]],
) -> tuple[list[list[float]], list[int], list[float], list[int]]:
    groups = _grouped(rows)
    ordered = [row for group in groups for row in group]
    return (
        [feature_vector(row["features"]) for row in ordered],
        [int(row["label"]) for row in ordered],
        [float(row["weight"]) for row in ordered],
        [len(group) for group in groups],
    )


def _ndcg(groups: list[list[dict[str, Any]]], score_key: str) -> float:
    values: list[float] = []
    for group in groups:
        ranked = sorted(group, key=lambda row: (-float(row[score_key]), str(row["offer_id"])))
        ideal = sorted((int(row["label"]) for row in group), reverse=True)
        dcg = sum(
            (2 ** int(row["label"]) - 1) / math.log2(index + 2)
            for index, row in enumerate(ranked[:10])
        )
        idcg = sum(
            (2**label - 1) / math.log2(index + 2)
            for index, label in enumerate(ideal[:10])
        )
        values.append(dcg / idcg if idcg else 1.0)
    return sum(values) / len(values) if values else 0.0


def _top_owner_concentration(
    groups: list[list[dict[str, Any]]], score_key: str
) -> float:
    owners: dict[str, int] = defaultdict(int)
    for group in groups:
        top = max(group, key=lambda row: (float(row[score_key]), str(row["offer_id"])))
        owners[str(top["candidate_owner_id"])] += 1
    return max(owners.values(), default=0) / len(groups) if groups else 0.0


def _evaluate(test_rows: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any], bool]:
    groups = _grouped(test_rows)
    baseline_ndcg = _ndcg(groups, "baseline_score")
    model_ndcg = _ndcg(groups, "model_score")
    baseline_concentration = _top_owner_concentration(groups, "baseline_score")
    model_concentration = _top_owner_concentration(groups, "model_score")
    metrics: dict[str, Any] = {
        "baseline_ndcg_at_10": baseline_ndcg,
        "model_ndcg_at_10": model_ndcg,
        "baseline_top_owner_concentration": baseline_concentration,
        "model_top_owner_concentration": model_concentration,
        "test_query_count": len(groups),
        # Reranking does not alter permission filtering or candidate recall.
        "candidate_recall_parity": 1.0,
    }
    slices: dict[str, Any] = {}
    slice_groups: dict[str, list[list[dict[str, Any]]]] = defaultdict(list)
    for group in groups:
        request_type = str(group[0].get("request_type", "OTHER"))
        circle = str(group[0].get("circle", "NONE"))
        slice_groups[f"type:{request_type}"].append(group)
        slice_groups[f"circle:{circle}"].append(group)
    slice_gate = True
    for name, selected in slice_groups.items():
        baseline = _ndcg(selected, "baseline_score")
        model = _ndcg(selected, "model_score")
        passed = model + 0.05 >= baseline
        slices[name] = {"baseline_ndcg_at_10": baseline, "model_ndcg_at_10": model, "passed": passed}
        slice_gate = slice_gate and passed
    passed = (
        model_ndcg >= baseline_ndcg
        and model_concentration <= baseline_concentration + 0.05
        and slice_gate
    )
    return metrics, slices, passed


def _track_with_mlflow(
    *,
    artifact_dir: Path,
    parameters: dict[str, Any],
    metrics: dict[str, Any],
    tracking_uri: str,
    registry_uri: str | None,
    experiment_name: str,
    model_name: str,
    tags: dict[str, str],
) -> tuple[str, str | None]:
    mlflow: Any = importlib.import_module("mlflow")
    mlflow.set_tracking_uri(tracking_uri)
    if registry_uri:
        mlflow.set_registry_uri(registry_uri)
    mlflow.set_experiment(experiment_name)
    with mlflow.start_run(tags=tags) as run:
        mlflow.log_params(parameters)
        mlflow.log_metrics(
            {key: float(value) for key, value in metrics.items() if isinstance(value, (int, float))}
        )
        mlflow.log_artifacts(str(artifact_dir), artifact_path="model")
        run_id = str(run.info.run_id)
        artifact_uri = str(run.info.artifact_uri).rstrip("/") + "/model"
    client = mlflow.tracking.MlflowClient()
    try:
        client.create_registered_model(model_name)
    except Exception as exc:
        if "already exists" not in str(exc).lower():
            raise
    registered = client.create_model_version(
        name=model_name,
        source=artifact_uri,
        run_id=run_id,
        tags=tags,
    )
    return run_id, str(registered.version)


def train_lambdarank(
    *,
    rows: list[dict[str, Any]],
    model_version: str,
    dataset_hash: str,
    feature_schema_version: str,
    feature_schema_hash: str,
    model_root: str,
    tracking_uri: str,
    registry_uri: str | None,
    experiment_name: str,
    registered_model_name: str,
    overrides: dict[str, Any] | None = None,
) -> TrainingResult:
    train_rows, validation_rows, test_rows = _split(deepcopy(rows))
    parameters: dict[str, Any] = {
        "objective": "lambdarank",
        "metric": "ndcg",
        "eval_at": [10],
        "label_gain": [0, 1, 3, 7, 15],
        "learning_rate": 0.05,
        "num_leaves": 7,
        "min_data_in_leaf": 1,
        "feature_fraction": 1.0,
        "bagging_fraction": 1.0,
        "num_iterations": 60,
        "verbosity": -1,
        "seed": 20261122,
        "num_threads": 1,
    }
    if overrides:
        allowed = {"learning_rate", "num_leaves", "min_data_in_leaf", "num_iterations"}
        unknown = set(overrides) - allowed
        if unknown:
            raise ModelTrainingError(f"Unsupported training parameters: {sorted(unknown)}")
        parameters.update(overrides)
    lightgbm: Any = importlib.import_module("lightgbm")
    numpy: Any = importlib.import_module("numpy")
    train_x, train_y, train_weight, train_group = _matrix(train_rows)
    validation_x, validation_y, validation_weight, validation_group = _matrix(validation_rows)
    train_data = lightgbm.Dataset(
        numpy.asarray(train_x, dtype=float),
        label=numpy.asarray(train_y, dtype=int),
        weight=numpy.asarray(train_weight, dtype=float),
        group=train_group,
        feature_name=list(FEATURE_NAMES),
    )
    validation_data = lightgbm.Dataset(
        numpy.asarray(validation_x, dtype=float),
        label=numpy.asarray(validation_y, dtype=int),
        weight=numpy.asarray(validation_weight, dtype=float),
        group=validation_group,
        feature_name=list(FEATURE_NAMES),
        reference=train_data,
    )
    booster: Any = lightgbm.train(
        parameters,
        train_data,
        valid_sets=[validation_data],
        callbacks=[lightgbm.early_stopping(10, verbose=False)],
    )
    test_x, _, _, _ = _matrix(test_rows)
    predictions = booster.predict(
        numpy.asarray(test_x, dtype=float), num_iteration=booster.best_iteration
    )
    for row, score in zip(test_rows, predictions, strict=True):
        row["model_score"] = float(score)
    metrics, slices, gate_passed = _evaluate(test_rows)
    metrics.update(
        {
            "train_row_count": len(train_rows),
            "validation_row_count": len(validation_rows),
            "test_row_count": len(test_rows),
            "best_iteration": int(booster.best_iteration),
        }
    )
    artifact_dir = Path(model_root).resolve() / model_version
    artifact_dir.mkdir(parents=True, exist_ok=False)
    model_path = artifact_dir / "model.txt"
    booster.save_model(str(model_path), num_iteration=booster.best_iteration)
    metadata = {
        "model_version": model_version,
        "dataset_hash": dataset_hash,
        "feature_schema_version": feature_schema_version,
        "feature_schema_hash": feature_schema_hash,
        "feature_names": FEATURE_NAMES,
        "parameters": parameters,
        "metrics": metrics,
        "slice_metrics": slices,
        "gate_passed": gate_passed,
    }
    (artifact_dir / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, sort_keys=True, indent=2), encoding="utf-8"
    )
    artifact_hash = hashlib.sha256(model_path.read_bytes()).hexdigest()
    run_id, registry_version = _track_with_mlflow(
        artifact_dir=artifact_dir,
        parameters=parameters,
        metrics=metrics,
        tracking_uri=tracking_uri,
        registry_uri=registry_uri,
        experiment_name=experiment_name,
        model_name=registered_model_name,
        tags={
            "model_version": model_version,
            "dataset_hash": dataset_hash,
            "feature_schema_hash": feature_schema_hash,
            "gate_status": "PASSED" if gate_passed else "FAILED",
        },
    )
    return TrainingResult(
        artifact_uri=str(model_path),
        artifact_hash=artifact_hash,
        parameters=parameters,
        metrics=metrics,
        slice_metrics=slices,
        gate_passed=gate_passed,
        mlflow_run_id=run_id,
        mlflow_model_version=registry_version,
    )
