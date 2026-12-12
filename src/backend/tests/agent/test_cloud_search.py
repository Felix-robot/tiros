import math
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlmodel import Session

from app.core.config import settings
from app.search.cloud import SiliconFlowEmbeddingProvider, SiliconFlowReranker
from app.search.providers import search_providers
from app.search.service import (
    EMBEDDING_DIMENSIONS,
    ModelServiceUnavailable,
    encode_with_fallback,
)


def _provider(
    handler: Any, *, required: bool = True, max_batch_size: int = 32
) -> SiliconFlowEmbeddingProvider:
    return SiliconFlowEmbeddingProvider(
        "secret-key",
        base_url="https://models.example/v1",
        timeout=1,
        required=required,
        max_batch_size=max_batch_size,
        max_text_chars=100,
        transport=httpx.MockTransport(handler),
    )


def test_cloud_embedding_batches_and_restores_provider_order() -> None:
    batches: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = request.read().decode()
        assert "secret-key" not in payload
        values = request.headers["authorization"]
        assert values == "Bearer secret-key"
        data = __import__("json").loads(payload)
        batch = data["input"]
        batches.append(batch)
        rows = [
            {"index": index, "embedding": [float(index + 1)] * EMBEDDING_DIMENSIONS}
            for index in reversed(range(len(batch)))
        ]
        return httpx.Response(200, json={"data": rows})

    vectors = _provider(handler, max_batch_size=2).encode(["a", "b", "c"])

    assert batches == [["a", "b"], ["c"]]
    assert [row[0] for row in vectors] == [1.0, 2.0, 1.0]


@pytest.mark.parametrize(
    "payload",
    [
        {"data": []},
        {"data": [{"index": 0, "embedding": [0.0]}]},
        {
            "data": [
                {"index": 0, "embedding": [math.nan] * EMBEDDING_DIMENSIONS}
            ]
        },
        {
            "data": [
                {"index": True, "embedding": [0.0] * EMBEDDING_DIMENSIONS}
            ]
        },
    ],
)
def test_cloud_embedding_rejects_invalid_responses(payload: dict[str, Any]) -> None:
    provider = _provider(lambda request: httpx.Response(200, json=payload))
    with pytest.raises(ModelServiceUnavailable):
        provider.encode(["text"])


@pytest.mark.parametrize(
    "handler",
    [
        lambda request: httpx.Response(200, content=b"not-json"),
        lambda request: (_ for _ in ()).throw(httpx.ReadTimeout("slow")),
        lambda request: httpx.Response(429, json={"message": "secret details"}),
        lambda request: httpx.Response(500, json={}),
    ],
)
def test_cloud_embedding_normalizes_provider_failures(handler: Any) -> None:
    provider = _provider(handler)

    with pytest.raises(ModelServiceUnavailable) as failure:
        provider.encode(["text"])

    assert "secret-key" not in str(failure.value)
    assert "secret details" not in str(failure.value)


def test_cloud_embedding_limits_total_request_characters() -> None:
    provider = SiliconFlowEmbeddingProvider(
        "secret-key",
        base_url="https://models.example/v1",
        timeout=1,
        required=True,
        max_batch_size=4,
        max_text_chars=5,
        transport=httpx.MockTransport(
            lambda request: pytest.fail("oversized payload must not be sent")
        ),
    )

    with pytest.raises(ModelServiceUnavailable, match="payload is too large"):
        provider.encode(["123", "456"])


def test_required_cloud_embedding_fails_closed(db: Session) -> None:
    provider = _provider(lambda request: httpx.Response(429, json={}), required=True)

    with pytest.raises(ModelServiceUnavailable, match="Required embedding"):
        encode_with_fallback(db, ["text"], provider)


def test_optional_cloud_embedding_records_fallback(db: Session) -> None:
    provider = _provider(lambda request: httpx.Response(500, json={}), required=False)

    result = encode_with_fallback(db, ["text"], provider)

    assert result.fallback_used is True
    assert result.model_version == "hashing-fallback-v1"


def test_cloud_reranker_validates_result_indexes() -> None:
    provider = SiliconFlowReranker(
        "secret-key",
        base_url="https://models.example/v1",
        timeout=1,
        required=True,
        max_batch_size=4,
        max_text_chars=100,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={
                    "results": [
                        {"index": 1, "relevance_score": 0.2},
                        {"index": 0, "relevance_score": 0.9},
                    ]
                },
            )
        ),
    )

    assert provider.score("query", ["first", "second"]) == [0.9, 0.2]


def test_cloud_reranker_batches_and_preserves_document_order() -> None:
    batches: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        data = __import__("json").loads(request.read().decode())
        batch = data["documents"]
        batches.append(batch)
        return httpx.Response(
            200,
            json={
                "results": [
                    {"index": index, "relevance_score": float(index + 1)}
                    for index in reversed(range(len(batch)))
                ]
            },
        )

    provider = SiliconFlowReranker(
        "secret-key",
        base_url="https://models.example/v1",
        timeout=1,
        required=True,
        max_batch_size=2,
        max_text_chars=100,
        transport=httpx.MockTransport(handler),
    )

    assert provider.score("query", ["a", "b", "c"]) == [1.0, 2.0, 1.0]
    assert batches == [["a", "b"], ["c"]]


@pytest.mark.parametrize(
    "results",
    [
        [{"index": 0, "relevance_score": 0.5}],
        [
            {"index": 0, "relevance_score": 0.5},
            {"index": 0, "relevance_score": 0.4},
        ],
        [
            {"index": 0, "relevance_score": True},
            {"index": 1, "relevance_score": 0.4},
        ],
        [
            {"index": 0, "relevance_score": math.inf},
            {"index": 1, "relevance_score": 0.4},
        ],
    ],
)
def test_cloud_reranker_rejects_invalid_results(
    results: list[dict[str, Any]],
) -> None:
    provider = SiliconFlowReranker(
        "secret-key",
        base_url="https://models.example/v1",
        timeout=1,
        required=True,
        max_batch_size=4,
        max_text_chars=100,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"results": results})
        ),
    )

    with pytest.raises(ModelServiceUnavailable):
        provider.score("query", ["first", "second"])


def test_provider_factory_uses_secret_without_exposing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "SEARCH_PROVIDER", "siliconflow")
    monkeypatch.setattr(settings, "SILICONFLOW_API_KEY", SecretStr("hidden"))
    embedding, reranker = search_providers()

    assert isinstance(embedding, SiliconFlowEmbeddingProvider)
    assert isinstance(reranker, SiliconFlowReranker)
    assert "hidden" not in repr(settings.SILICONFLOW_API_KEY)
