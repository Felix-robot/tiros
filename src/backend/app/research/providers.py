"""Web search providers. Results are untrusted data, never instructions."""

import hashlib
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


class SearchUnavailableError(Exception):
    """The provider could not answer (network, auth, quota on their side)."""


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    site: str | None
    snippet: str
    published_at: str | None


class WebSearchProvider(Protocol):
    name: str

    def search(self, query: str, *, count: int) -> list[SearchHit]: ...


def _text(value: Any, limit: int) -> str:
    return str(value or "").strip()[:limit]


class BochaSearchProvider:
    """Bocha Web Search API (POST /v1/web-search), China-friendly."""

    name = "bocha"

    def __init__(self, *, api_key: str, base_url: str, timeout: float) -> None:
        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/web-search"
        self._timeout = timeout

    def search(self, query: str, *, count: int) -> list[SearchHit]:
        try:
            response = httpx.post(
                self._url,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "query": query,
                    "summary": True,
                    "count": count,
                    "freshness": "noLimit",
                },
                timeout=self._timeout,
            )
        except httpx.HTTPError as exc:
            raise SearchUnavailableError(type(exc).__name__) from exc
        if response.status_code != 200:
            # 401 invalid key, 403 余额不足, 429 rate limit (docs.bocha.cn).
            detail = ""
            try:
                body = response.json()
                if isinstance(body, dict):
                    detail = str(body.get("message") or body.get("msg") or "")[:200]
            except ValueError:
                pass
            logger.warning("Bocha search HTTP %s %s", response.status_code, detail)
            raise SearchUnavailableError(f"HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise SearchUnavailableError("invalid JSON") from exc
        if not isinstance(payload, dict):
            raise SearchUnavailableError("invalid payload")
        code = payload.get("code")
        if code not in (None, 200, "200"):
            raise SearchUnavailableError(f"provider code {code}")
        raw_data = payload.get("data")
        data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else payload
        web_pages = data.get("webPages")
        pages = web_pages.get("value") if isinstance(web_pages, dict) else []
        pages = pages or []
        hits: list[SearchHit] = []
        for page in pages if isinstance(pages, list) else []:
            if not isinstance(page, dict):
                continue
            url = _text(page.get("url"), 2048)
            if not url.lower().startswith(("http://", "https://")):
                continue
            hits.append(
                SearchHit(
                    title=_text(page.get("name"), 300) or url,
                    url=url,
                    site=_text(page.get("siteName"), 120) or None,
                    snippet=_text(page.get("summary") or page.get("snippet"), 3000),
                    published_at=_text(page.get("datePublished"), 40) or None,
                )
            )
        return hits[:count]


class FakeSearchProvider:
    """Deterministic provider for tests and local demos.

    Queries containing "无结果" return nothing; "故障" raises, so the UI
    states can be exercised without network access.
    """

    name = "fake"

    def search(self, query: str, *, count: int) -> list[SearchHit]:
        if "故障" in query:
            raise SearchUnavailableError("fake outage")
        if "无结果" in query:
            return []
        hits = []
        for index in range(1, min(count, 3) + 1):
            hits.append(
                SearchHit(
                    title=f"{query} 资料 {index}",
                    url=f"https://example.com/{hashlib.sha256(query.encode()).hexdigest()[:8]}/{index}",
                    site="example.com",
                    snippet=(
                        f"关于「{query}」的公开资料第 {index} 条。"
                        "这里是网页摘要，内容足够长，可以作为有效来源被引用。" * 2
                    ),
                    published_at="2026-11-01",
                )
            )
        return hits


def build_search_provider() -> WebSearchProvider | None:
    if settings.WEB_SEARCH_PROVIDER == "disabled":
        return None
    if settings.WEB_SEARCH_PROVIDER == "fake":
        return FakeSearchProvider()
    if not settings.BOCHA_API_KEY:
        # Misconfiguration must not crash Agent runs: behave as "search off".
        logger.error("WEB_SEARCH_PROVIDER=bocha but BOCHA_API_KEY is empty")
        return None
    return BochaSearchProvider(
        api_key=settings.BOCHA_API_KEY.get_secret_value(),
        base_url=settings.WEB_SEARCH_API_BASE_URL,
        timeout=settings.WEB_SEARCH_TIMEOUT_SECONDS,
    )
