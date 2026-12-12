import hashlib
import json
import math
from typing import Any

FEATURE_SCHEMA_VERSION = "ranking-features-v1"
FEATURE_NAMES = (
    "required_tag_ratio",
    "optional_tag_ratio",
    "keyword_ratio",
    "freshness",
    "exposure_penalty",
    "semantic_forward",
    "rrf",
    "reranker_missing",
)


class FeatureSchemaError(ValueError):
    pass


def feature_schema_hash() -> str:
    payload = {"version": FEATURE_SCHEMA_VERSION, "features": FEATURE_NAMES}
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def feature_vector(features: dict[str, Any]) -> list[float]:
    values: list[float] = []
    for name in FEATURE_NAMES:
        if name not in features:
            raise FeatureSchemaError(f"Missing ranking feature: {name}")
        value = float(features[name])
        if not math.isfinite(value):
            raise FeatureSchemaError(f"Non-finite ranking feature: {name}")
        values.append(value)
    return values


def feature_record(features: dict[str, Any]) -> dict[str, float]:
    return dict(zip(FEATURE_NAMES, feature_vector(features), strict=True))


def rule_score(features: dict[str, Any], weights: dict[str, Any]) -> float:
    feature_vector(features)
    score = sum(
        float(features[name]) * float(weight) for name, weight in weights.items()
    ) - float(features["exposure_penalty"])
    return max(0.0, score)
