from app.core.config import settings
from app.search.cloud import SiliconFlowEmbeddingProvider, SiliconFlowReranker
from app.search.service import (
    EmbeddingProvider,
    HttpEmbeddingProvider,
    HttpReranker,
    ModelServiceUnavailable,
    Reranker,
)


def search_providers() -> tuple[EmbeddingProvider | None, Reranker | None]:
    """Return the one configured search backend for online and worker paths."""
    if settings.SEARCH_PROVIDER == "siliconflow":
        if settings.SILICONFLOW_API_KEY is None:
            raise ModelServiceUnavailable("SILICONFLOW_API_KEY is not configured")
        key = settings.SILICONFLOW_API_KEY.get_secret_value()
        return (
            SiliconFlowEmbeddingProvider(
                key,
                base_url=settings.SEARCH_API_BASE_URL,
                timeout=settings.MODEL_SERVICE_TIMEOUT_SECONDS,
                required=settings.SEARCH_CLOUD_REQUIRED,
                max_batch_size=settings.SEARCH_MAX_BATCH_SIZE,
                max_text_chars=settings.SEARCH_MAX_TEXT_CHARS,
            ),
            SiliconFlowReranker(
                key,
                base_url=settings.SEARCH_API_BASE_URL,
                timeout=settings.MODEL_SERVICE_TIMEOUT_SECONDS,
                required=settings.SEARCH_CLOUD_REQUIRED,
                max_batch_size=settings.SEARCH_MAX_BATCH_SIZE,
                max_text_chars=settings.SEARCH_MAX_TEXT_CHARS,
            ),
        )
    if settings.MODEL_SERVICE_URL:
        return (
            HttpEmbeddingProvider(
                settings.MODEL_SERVICE_URL, settings.MODEL_SERVICE_TIMEOUT_SECONDS
            ),
            HttpReranker(
                settings.MODEL_SERVICE_URL, settings.MODEL_SERVICE_TIMEOUT_SECONDS
            ),
        )
    return None, None
