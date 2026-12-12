import hashlib
import math
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, cast

import httpx
from sqlmodel import Session, col, select

from app.agent.models import ModelInferenceMetric, Offer, SearchEmbedding

EMBEDDING_DIMENSIONS = 1024
EMBEDDING_MODEL = "BAAI/bge-m3"
EMBEDDING_TEMPLATE_VERSION = "offer-query-v1"
RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"


class ModelServiceUnavailable(RuntimeError):
    pass


class EmbeddingProvider(Protocol):
    model_version: str

    def encode(self, texts: Sequence[str]) -> list[list[float]]: ...


class Reranker(Protocol):
    model_version: str

    def score(self, query: str, documents: Sequence[str]) -> list[float]: ...


def _normalized(values: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in values))
    return [value / norm for value in values] if norm else values


class HashingEmbeddingProvider:
    """Offline fallback that preserves deterministic retrieval, not a BGE substitute."""

    model_version = "hashing-fallback-v1"

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * EMBEDDING_DIMENSIONS
            normalized = text.casefold().replace("全职创业", "创业").replace("市场营销", "市场")
            tokens = normalized.split()
            tokens.extend(
                normalized[index : index + 2]
                for index in range(max(0, len(normalized) - 1))
            )
            for token in tokens:
                digest = hashlib.sha256(token.encode()).digest()
                index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIMENSIONS
                vector[index] += 1.0 if digest[4] % 2 else -1.0
            vectors.append(_normalized(vector))
        return vectors


class BgeM3EmbeddingProvider:
    """Lazy FlagEmbedding adapter; model weights are loaded only by model workers."""

    model_version = EMBEDDING_MODEL

    def __init__(self) -> None:
        try:
            from FlagEmbedding import BGEM3FlagModel  # type: ignore[import-not-found]
        except ImportError as exc:
            raise ModelServiceUnavailable("FlagEmbedding is not installed") from exc
        self._model = BGEM3FlagModel(EMBEDDING_MODEL, use_fp16=False)

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        result = self._model.encode(list(texts), batch_size=16, max_length=8192)
        dense = result["dense_vecs"]
        return [list(map(float, row)) for row in dense]


class BgeReranker:
    model_version = RERANKER_MODEL

    def __init__(self) -> None:
        try:
            from FlagEmbedding import FlagReranker
        except ImportError as exc:
            raise ModelServiceUnavailable("FlagEmbedding is not installed") from exc
        self._model = FlagReranker(RERANKER_MODEL, use_fp16=False)

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        if not documents:
            return []
        scores = self._model.compute_score(
            [[query, document] for document in documents], normalize=True
        )
        if isinstance(scores, float):
            return [scores]
        return [float(score) for score in scores]


class HttpEmbeddingProvider:
    model_version = EMBEDDING_MODEL

    def __init__(self, base_url: str, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.fallback_used = False

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        response = httpx.post(
            f"{self.base_url}/embed",
            json={"texts": list(texts)},
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        self.model_version = str(payload["model_version"])
        self.fallback_used = bool(payload.get("fallback", False))
        return cast(list[list[float]], payload["vectors"])


class HttpReranker:
    model_version = RERANKER_MODEL

    def __init__(self, base_url: str, timeout: float = 10.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        response = httpx.post(
            f"{self.base_url}/rerank",
            json={"query": query, "documents": list(documents)},
            timeout=self.timeout,
        )
        response.raise_for_status()
        return cast(list[float], response.json()["scores"])


@dataclass(frozen=True)
class ModelCall:
    values: list[list[float]]
    model_version: str
    fallback_used: bool


def encode_with_fallback(
    session: Session,
    texts: Sequence[str],
    primary: EmbeddingProvider | None,
    fallback: EmbeddingProvider | None = None,
) -> ModelCall:
    fallback = fallback or HashingEmbeddingProvider()
    started = time.perf_counter()
    provider = primary or fallback
    fallback_used = primary is None
    error_code: str | None = None
    try:
        values = provider.encode(texts)
        fallback_used = fallback_used or bool(
            getattr(provider, "fallback_used", False)
        )
    except Exception as exc:
        if bool(getattr(provider, "required", False)):
            raise ModelServiceUnavailable(
                "Required embedding service unavailable"
            ) from exc
        error_code = type(exc).__name__
        provider = fallback
        fallback_used = True
        values = provider.encode(texts)
    session.add(
        ModelInferenceMetric(
            model_type="EMBEDDING",
            model_version=provider.model_version,
            status="FALLBACK" if fallback_used else "SUCCEEDED",
            latency_ms=int((time.perf_counter() - started) * 1000),
            batch_size=max(1, len(texts)),
            fallback_used=fallback_used,
            error_code=error_code,
        )
    )
    return ModelCall(values, provider.model_version, fallback_used)


def offer_document(offer: Offer) -> str:
    return (
        f"可提供内容: {offer.title} {offer.description or ''}\n"
        f"相关能力: {' '.join(offer.tags)}\n"
        f"当前可用性: {offer.availability}\n地点: {offer.location or '远程'}"
    )


def request_query(snapshot: dict[str, object]) -> str:
    required = cast(list[Any], snapshot.get("required_tags", []))
    optional = cast(list[Any], snapshot.get("optional_tags", []))
    return (
        f"需求目标: {snapshot.get('goal', '')} {snapshot.get('raw_text', '')}\n"
        f"必须条件: {' '.join(map(str, required))}\n"
        f"可选条件: {' '.join(map(str, optional))}\n"
        f"时间地点: {snapshot.get('location') or '远程'}"
    )


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def ensure_offer_embeddings(
    session: Session,
    offers: Sequence[Offer],
    *,
    provider: EmbeddingProvider | None = None,
) -> tuple[dict[uuid.UUID, list[float]], str, bool]:
    result: dict[uuid.UUID, list[float]] = {}
    missing: list[Offer] = []
    documents: list[str] = []
    fallback = HashingEmbeddingProvider()
    expected_model = provider.model_version if provider else fallback.model_version
    for offer in offers:
        document = offer_document(offer)
        existing = session.exec(
            select(SearchEmbedding).where(
                SearchEmbedding.resource_type == "OFFER",
                SearchEmbedding.resource_id == offer.id,
                SearchEmbedding.text_hash == text_hash(document),
                SearchEmbedding.model_version == expected_model,
            )
        ).first()
        if existing:
            result[offer.id] = list(existing.embedding)
        else:
            missing.append(offer)
            documents.append(document)
    fallback_used = provider is None
    if missing:
        call = encode_with_fallback(session, documents, provider, fallback)
        expected_model = call.model_version
        fallback_used = call.fallback_used
        for offer, document, vector in zip(missing, documents, call.values, strict=True):
            digest = text_hash(document)
            actual = session.exec(
                select(SearchEmbedding).where(
                    SearchEmbedding.resource_type == "OFFER",
                    SearchEmbedding.resource_id == offer.id,
                    SearchEmbedding.text_hash == digest,
                    SearchEmbedding.model_version == call.model_version,
                )
            ).first()
            if actual:
                result[offer.id] = list(actual.embedding)
            else:
                stale = session.exec(
                    select(SearchEmbedding).where(
                        SearchEmbedding.resource_type == "OFFER",
                        SearchEmbedding.resource_id == offer.id,
                        SearchEmbedding.model_version == call.model_version,
                        SearchEmbedding.text_hash != digest,
                    )
                ).all()
                for old in stale:
                    session.delete(old)
                item = SearchEmbedding(
                    resource_type="OFFER",
                    resource_id=offer.id,
                    owner_id=offer.owner_id,
                    text_hash=digest,
                    model_version=call.model_version,
                    template_version=EMBEDDING_TEMPLATE_VERSION,
                    embedding=vector,
                )
                session.add(item)
                result[offer.id] = vector
    return result, expected_model, fallback_used


def dense_recall(
    session: Session,
    *,
    query_vector: Sequence[float],
    eligible_ids: Sequence[uuid.UUID],
    model_version: str,
    limit: int,
) -> dict[uuid.UUID, float]:
    if not eligible_ids:
        return {}
    session.flush()
    if session.bind and session.bind.dialect.name == "postgresql":
        table = cast(Any, SearchEmbedding).__table__
        distance = table.c.embedding.cosine_distance(list(query_vector))
        statement = (
            select(SearchEmbedding.resource_id, distance.label("distance"))
            .where(
                SearchEmbedding.resource_type == "OFFER",
                SearchEmbedding.model_version == model_version,
                col(SearchEmbedding.resource_id).in_(list(eligible_ids)),
            )
            .order_by(distance)
            .limit(limit)
        )
        rows = session.exec(statement).all()
        return {
            resource_id: max(0.0, min(1.0, 1.0 - float(distance_value)))
            for resource_id, distance_value in rows
        }
    embeddings = session.exec(
        select(SearchEmbedding).where(
            SearchEmbedding.resource_type == "OFFER",
            SearchEmbedding.model_version == model_version,
            col(SearchEmbedding.resource_id).in_(list(eligible_ids)),
        )
    ).all()
    rows = [
        (item.resource_id, cosine_similarity(query_vector, item.embedding))
        for item in embeddings
    ]
    return dict(sorted(rows, key=lambda row: (-row[1], str(row[0])))[:limit])


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    return max(0.0, min(1.0, sum(a * b for a, b in zip(left, right, strict=True))))


def weighted_rrf(
    ranked_sources: Mapping[str, Sequence[uuid.UUID]],
    weights: Mapping[str, float],
    *,
    k: int = 60,
    limit: int = 300,
) -> list[tuple[uuid.UUID, float, list[str]]]:
    scores: dict[uuid.UUID, float] = {}
    sources: dict[uuid.UUID, list[str]] = {}
    for source, identifiers in ranked_sources.items():
        weight = weights.get(source, 1.0)
        for rank, identifier in enumerate(identifiers, 1):
            scores[identifier] = scores.get(identifier, 0.0) + weight / (k + rank)
            sources.setdefault(identifier, []).append(source)
    rows = [(identifier, score, sources[identifier]) for identifier, score in scores.items()]
    rows.sort(key=lambda row: (-row[1], str(row[0])))
    return rows[:limit]


def ranks_by_score(rows: Iterable[tuple[uuid.UUID, float]]) -> list[uuid.UUID]:
    return [identifier for identifier, _ in sorted(rows, key=lambda row: (-row[1], str(row[0])))]
