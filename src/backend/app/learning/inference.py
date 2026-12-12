import hashlib
import importlib
import uuid
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlmodel import Session, select

from app.agent.models import RankingDeployment, RankingModelVersion
from app.learning.features import feature_schema_hash, feature_vector


@dataclass(frozen=True)
class RankingDecision:
    use_model: bool
    variant: str
    model: RankingModelVersion | None
    deployment_version: int | None


def select_ranking_strategy(session: Session, owner_id: uuid.UUID) -> RankingDecision:
    deployment = session.exec(
        select(RankingDeployment).where(RankingDeployment.environment == "production")
    ).first()
    if not deployment or deployment.mode != "MODEL" or deployment.active_model_id is None:
        return RankingDecision(False, "RULES", None, deployment.version if deployment else None)
    model = session.get(RankingModelVersion, deployment.active_model_id)
    if not model or model.gate_status != "PASSED" or model.status != "ACTIVE":
        return RankingDecision(False, "RULES_SAFETY_FALLBACK", None, deployment.version)
    bucket = int.from_bytes(
        hashlib.sha256(f"ranking:{deployment.id}:{owner_id}".encode()).digest()[:4], "big"
    ) % 100
    if bucket >= deployment.traffic_percentage:
        return RankingDecision(False, "RULES_CONTROL", model, deployment.version)
    return RankingDecision(True, "MODEL_TREATMENT", model, deployment.version)


@lru_cache(maxsize=8)
def _load_booster(artifact_uri: str, artifact_hash: str) -> Any:
    path = Path(artifact_uri)
    if hashlib.sha256(path.read_bytes()).hexdigest() != artifact_hash:
        raise ValueError("Ranking model artifact hash mismatch")
    lightgbm: Any = importlib.import_module("lightgbm")
    return lightgbm.Booster(model_file=str(path))


def predict_score(model: RankingModelVersion, features: dict[str, Any]) -> float:
    if model.feature_schema_hash != feature_schema_hash():
        raise ValueError("Ranking model feature schema is incompatible")
    booster = _load_booster(model.artifact_uri, model.artifact_hash)
    prediction = booster.predict([feature_vector(features)])
    return float(prediction[0])
