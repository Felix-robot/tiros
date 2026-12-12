import hashlib
import math
import os
from functools import lru_cache
from typing import Any, Protocol

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

DIMENSIONS = 1024
EMBEDDING_MODEL = "BAAI/bge-m3"
RERANKER_MODEL = "BAAI/bge-reranker-v2-m3"

app = FastAPI(title="Local BGE Model Service", version="1.0.0")


def env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.casefold() in {"1", "true", "yes", "on"}


@lru_cache
def model_device() -> str:
    configured = os.getenv("MODEL_DEVICE", "auto").casefold()
    if configured == "auto":
        try:
            import torch

            return "cuda:0" if torch.cuda.is_available() else "cpu"
        except ImportError:
            return "cpu"
    if configured.startswith("cuda"):
        try:
            import torch
        except ImportError as exc:
            raise RuntimeError("CUDA was requested but PyTorch is unavailable") from exc
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but is unavailable")
    if configured != "cpu" and not configured.startswith("cuda"):
        raise RuntimeError(f"Unsupported MODEL_DEVICE: {configured}")
    return configured


def use_fp16() -> bool:
    return env_bool("MODEL_USE_FP16", model_device().startswith("cuda"))


def positive_int(name: str, default: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < 1:
        raise RuntimeError(f"{name} must be positive")
    return value


class EmbeddingModel(Protocol):
    model_version: str

    def encode(self, texts: list[str]) -> list[list[float]]: ...


class RerankerModel(Protocol):
    model_version: str

    def score(self, query: str, documents: list[str]) -> list[float]: ...


class HashingModel:
    model_version = "hashing-fallback-v1"

    def encode(self, texts: list[str]) -> list[list[float]]:
        rows: list[list[float]] = []
        for text in texts:
            vector = [0.0] * DIMENSIONS
            normalized = text.casefold()
            tokens = normalized.split() + [
                normalized[index : index + 2]
                for index in range(max(0, len(normalized) - 1))
            ]
            for token in tokens:
                digest = hashlib.sha256(token.encode()).digest()
                vector[int.from_bytes(digest[:4], "big") % DIMENSIONS] += (
                    1.0 if digest[4] % 2 else -1.0
                )
            norm = math.sqrt(sum(value * value for value in vector))
            rows.append([value / norm for value in vector] if norm else vector)
        return rows


class BgeEmbeddingModel:
    model_version = EMBEDDING_MODEL

    def __init__(self) -> None:
        from FlagEmbedding import BGEM3FlagModel

        self.model: Any = BGEM3FlagModel(
            EMBEDDING_MODEL,
            use_fp16=use_fp16(),
            devices=[model_device()],
            cache_dir=os.getenv("HF_HOME"),
        )

    def encode(self, texts: list[str]) -> list[list[float]]:
        result = self.model.encode(
            texts,
            batch_size=positive_int("MODEL_EMBED_BATCH_SIZE", 8),
            max_length=positive_int("MODEL_EMBED_MAX_LENGTH", 2048),
            return_dense=True,
            return_sparse=False,
            return_colbert_vecs=False,
        )
        return result["dense_vecs"].tolist()


class BgeRerankerModel:
    model_version = RERANKER_MODEL

    def __init__(self) -> None:
        from FlagEmbedding import FlagReranker

        self.model: Any = FlagReranker(
            RERANKER_MODEL,
            use_fp16=use_fp16(),
            devices=[model_device()],
            cache_dir=os.getenv("HF_HOME"),
            batch_size=positive_int("MODEL_RERANK_BATCH_SIZE", 8),
            query_max_length=positive_int("MODEL_RERANK_QUERY_MAX_LENGTH", 256),
            passage_max_length=positive_int("MODEL_RERANK_PASSAGE_MAX_LENGTH", 512),
        )

    def score(self, query: str, documents: list[str]) -> list[float]:
        values = self.model.compute_score(
            [[query, document] for document in documents], normalize=True
        )
        return (
            [float(values)] if isinstance(values, float) else list(map(float, values))
        )


class EmbedRequest(BaseModel):
    texts: list[str] = Field(min_length=1, max_length=64)


class RerankRequest(BaseModel):
    query: str = Field(min_length=1, max_length=20_000)
    documents: list[str] = Field(max_length=80)


@lru_cache
def embedding_model() -> EmbeddingModel:
    return (
        BgeEmbeddingModel() if os.getenv("MODEL_BACKEND") == "bge" else HashingModel()
    )


@lru_cache
def reranker_model() -> RerankerModel:
    if os.getenv("MODEL_BACKEND") != "bge":
        raise RuntimeError("BGE reranker is disabled")
    return BgeRerankerModel()


@app.get("/health")
def health() -> dict[str, Any]:
    backend = os.getenv("MODEL_BACKEND", "hashing")
    device = model_device() if backend == "bge" else "cpu"
    return {
        "status": "ok",
        "backend": backend,
        "device": device,
        "fp16": use_fp16() if backend == "bge" else False,
        "embedding_loaded": embedding_model.cache_info().currsize > 0,
        "reranker_loaded": reranker_model.cache_info().currsize > 0,
    }


@app.post("/embed")
def embed(payload: EmbedRequest) -> dict[str, Any]:
    try:
        model = embedding_model()
        return {
            "vectors": model.encode(payload.texts),
            "model_version": model.model_version,
            "fallback": isinstance(model, HashingModel),
        }
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="Embedding model unavailable"
        ) from exc


@app.post("/rerank")
def rerank(payload: RerankRequest) -> dict[str, Any]:
    try:
        model = reranker_model()
        return {
            "scores": model.score(payload.query, payload.documents),
            "model_version": model.model_version,
        }
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Reranker unavailable") from exc
