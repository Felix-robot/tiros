"""Validated adapters for SiliconFlow's standard embedding and rerank APIs."""

import math
from collections.abc import Sequence
from typing import Any

import httpx

from app.search.service import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL,
    RERANKER_MODEL,
    ModelServiceUnavailable,
)


class _SiliconFlow:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str,
        timeout: float,
        required: bool,
        max_batch_size: int,
        max_text_chars: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key.strip():
            raise ModelServiceUnavailable("SiliconFlow API key is missing")
        if not base_url.startswith("https://"):
            raise ModelServiceUnavailable("Cloud search API must use HTTPS")
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.required = required
        self.max_batch_size = max(1, min(max_batch_size, 256))
        self.max_text_chars = max(1, max_text_chars)
        self._transport = transport

    def _validate_texts(self, texts: Sequence[str]) -> None:
        if any(len(text) > self.max_text_chars for text in texts):
            raise ModelServiceUnavailable("Cloud search input is too large")

    def _validate_payload(self, texts: Sequence[str]) -> None:
        self._validate_texts(texts)
        if sum(len(text) for text in texts) > self.max_text_chars:
            raise ModelServiceUnavailable("Cloud search payload is too large")

    def _post(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            with httpx.Client(timeout=self.timeout, transport=self._transport) as client:
                response = client.post(
                    f"{self._base_url}/{endpoint}",
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                )
            if response.status_code != 200:
                # Never include provider bodies or credentials in application errors.
                raise ModelServiceUnavailable(
                    f"SiliconFlow {endpoint} HTTP {response.status_code}"
                )
            data = response.json()
            if not isinstance(data, dict):
                raise ValueError("Expected an object")
            return data
        except ModelServiceUnavailable:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise ModelServiceUnavailable(
                f"SiliconFlow {endpoint} unavailable ({type(exc).__name__})"
            ) from None

    @staticmethod
    def _ordered(rows: Any, count: int, field: str) -> list[Any]:
        if not isinstance(rows, list) or len(rows) != count:
            raise ModelServiceUnavailable("Invalid SiliconFlow result count")
        ordered: list[Any] = [None] * count
        seen: set[int] = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ModelServiceUnavailable("Invalid SiliconFlow result row")
            index = row.get("index")
            if type(index) is not int or not 0 <= index < count or index in seen:
                raise ModelServiceUnavailable("Invalid SiliconFlow result index")
            seen.add(index)
            if field not in row:
                raise ModelServiceUnavailable("Missing SiliconFlow result value")
            ordered[index] = row[field]
        return ordered

    @staticmethod
    def _number(value: Any) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ModelServiceUnavailable("Invalid SiliconFlow numeric value")
        result = float(value)
        if not math.isfinite(result):
            raise ModelServiceUnavailable("Non-finite SiliconFlow numeric value")
        return result


class SiliconFlowEmbeddingProvider(_SiliconFlow):
    model_version = EMBEDDING_MODEL

    def encode(self, texts: Sequence[str]) -> list[list[float]]:
        self._validate_texts(texts)
        vectors: list[list[float]] = []
        for offset in range(0, len(texts), self.max_batch_size):
            batch = list(texts[offset : offset + self.max_batch_size])
            self._validate_payload(batch)
            payload = self._post(
                "embeddings",
                {
                    "model": self.model_version,
                    "input": batch,
                    "encoding_format": "float",
                },
            )
            rows = self._ordered(payload.get("data"), len(batch), "embedding")
            for row in rows:
                if not isinstance(row, list) or len(row) != EMBEDDING_DIMENSIONS:
                    raise ModelServiceUnavailable(
                        "Invalid SiliconFlow embedding dimensions"
                    )
                vectors.append([self._number(value) for value in row])
        return vectors


class SiliconFlowReranker(_SiliconFlow):
    model_version = RERANKER_MODEL

    def score(self, query: str, documents: Sequence[str]) -> list[float]:
        if not documents:
            return []
        self._validate_texts([query, *documents])
        scores: list[float] = []
        for offset in range(0, len(documents), self.max_batch_size):
            batch = list(documents[offset : offset + self.max_batch_size])
            self._validate_payload([query, *batch])
            payload = self._post(
                "rerank",
                {
                    "model": self.model_version,
                    "query": query,
                    "documents": batch,
                    "top_n": len(batch),
                    "return_documents": False,
                },
            )
            scores.extend(
                self._number(value)
                for value in self._ordered(
                    payload.get("results"), len(batch), "relevance_score"
                )
            )
        return scores
