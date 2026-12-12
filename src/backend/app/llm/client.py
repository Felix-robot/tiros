from typing import Any

from openai import OpenAI

from app.core.config import settings


def openai_client(
    *, api_key: str | None = None, base_url: str | None = None
) -> OpenAI:
    """Build the one configured OpenAI-compatible transport.

    Retries stay disabled here because the agent state machine owns retry and
    failure semantics. This avoids hidden duplicate model calls.
    """
    resolved_key = api_key or settings.LLM_API_KEY
    if not resolved_key:
        raise RuntimeError("LLM_API_KEY is required when LLM_PROVIDER=openai")
    return OpenAI(
        api_key=resolved_key,
        base_url=base_url or settings.LLM_BASE_URL,
        timeout=settings.LLM_TIMEOUT_SECONDS,
        max_retries=settings.LLM_MAX_RETRIES,
    )


def provider_extra_body() -> dict[str, Any] | None:
    if settings.LLM_ENABLE_THINKING is None:
        return None
    return {"enable_thinking": settings.LLM_ENABLE_THINKING}
