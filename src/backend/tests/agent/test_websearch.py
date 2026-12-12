"""Quick web look-ups (app/agent/websearch.py): providers, no links, cache,
quota, the chat tool and the group @Tiro reply, all without network."""

import uuid
from collections.abc import Generator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlmodel import Session

from app.agent import websearch
from app.agent.websearch import lookup
from app.core.config import settings
from app.core.ratelimit import reset_memory_counters
from app.research.providers import SearchHit, SearchUnavailableError
from tests.messaging.test_messaging import messaging_fixture


class CountingProvider:
    def __init__(self, name: str = "fake", fail: bool = False) -> None:
        self.name = name
        self.fail = fail
        self.calls: list[str] = []

    def search(self, query: str, *, count: int) -> list[SearchHit]:
        self.calls.append(query)
        if self.fail:
            raise SearchUnavailableError("down")
        return [
            SearchHit(
                title=f"{query} 是什么梗 https://a.example.com/x",
                url="https://www.zhihu.com/question/1",
                site=None,
                snippet="出自一段采访视频，见 https://v.example.com/abc 和 www.example.org/p ，意思是很洋气。",
                published_at=None,
            )
            for _ in range(7)
        ][:count]


@pytest.fixture(autouse=True)
def clean() -> Generator[None]:
    websearch.reset_cache()
    reset_memory_counters()
    yield
    websearch.reset_cache()
    reset_memory_counters()


def _use(monkeypatch: pytest.MonkeyPatch, *providers: Any) -> None:
    monkeypatch.setattr(websearch, "_providers", lambda: list(providers))


def test_follows_the_research_switch_and_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "WEB_SEARCH_PROVIDER", "bocha")
    monkeypatch.setattr(settings, "BOCHA_API_KEY", None)
    monkeypatch.setattr(settings, "TAVILY_API_KEY", None)
    assert not websearch.websearch_enabled()
    assert lookup("city不city", user_id=uuid.uuid4()).status == "disabled"
    monkeypatch.setattr(settings, "TAVILY_API_KEY", SecretStr("tvly-x"))
    assert [p.name for p in websearch._providers()] == ["tavily"]
    monkeypatch.setattr(settings, "BOCHA_API_KEY", SecretStr("sk-x"))
    assert [p.name for p in websearch._providers()] == ["bocha", "tavily"]
    monkeypatch.setattr(settings, "WEB_SEARCH_PROVIDER", "disabled")
    assert not websearch.websearch_enabled()


def test_top5_without_links_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = CountingProvider()
    _use(monkeypatch, provider)
    user = uuid.uuid4()
    result = lookup("  city不city ", user_id=user)
    assert result.status == "ok" and len(result.hits) == 5
    text = result.for_model()
    assert "http" not in text and "www." not in text and "example" not in text
    assert "zhihu.com" in text  # the site name stays
    again = lookup("city不city", user_id=user)
    assert again.cached and again.hits == result.hits
    assert provider.calls == ["city不city"]


def test_falls_back_to_second_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    bocha, tavily = CountingProvider("bocha", fail=True), CountingProvider("tavily")
    _use(monkeypatch, bocha, tavily)
    result = lookup("班味", user_id=uuid.uuid4())
    assert result.status == "ok" and result.provider == "tavily"
    assert bocha.calls == tavily.calls == ["班味"]
    _use(monkeypatch, CountingProvider("bocha", fail=True))
    assert lookup("另一个词", user_id=uuid.uuid4()).status == "unavailable"


def test_daily_cap_per_user_and_site(monkeypatch: pytest.MonkeyPatch) -> None:
    _use(monkeypatch, CountingProvider())
    monkeypatch.setattr(settings, "WEBSEARCH_DAILY_PER_USER", 2)
    user = uuid.uuid4()
    assert lookup("梗一", user_id=user).status == "ok"
    assert lookup("梗二", user_id=user).status == "ok"
    capped = lookup("梗三", user_id=user)
    assert capped.status == "quota_exceeded" and "用完" in capped.for_model()
    assert lookup("梗一", user_id=user).cached  # cached answers are free
    assert lookup("梗三", user_id=uuid.uuid4()).status == "ok"
    monkeypatch.setattr(settings, "WEBSEARCH_DAILY_GLOBAL", 3)
    assert lookup("梗四", user_id=uuid.uuid4()).status == "quota_exceeded"


def test_tavily_response_parsing(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_post(url: str, **kwargs: Any) -> httpx.Response:
        seen.update(url=url, **kwargs)
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Labubu",
                        "url": "https://www.example.com/a",
                        "content": "a toy",
                        "score": 0.9,
                    }
                ]
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(websearch.httpx, "post", fake_post)
    provider = websearch.TavilySearchProvider(api_key="tvly-k", timeout=5)
    hits = provider.search("labubu", count=5)
    assert seen["url"] == "https://api.tavily.com/search"
    assert seen["headers"]["Authorization"] == "Bearer tvly-k"
    assert seen["json"]["max_results"] == 5 and seen["timeout"] == 5
    assert hits[0].title == "Labubu" and websearch._site(hits[0]) == "example.com"


def test_web_search_tool(monkeypatch: pytest.MonkeyPatch, db: Session) -> None:
    from app.agent.schemas import WebSearchArgs
    from app.agent.tools import ToolContext, ToolRegistry

    _use(monkeypatch, CountingProvider())
    tool = ToolRegistry().get("web_search")
    context = ToolContext(
        session=db,
        user_id=uuid.uuid4(),
        agent_session_id=uuid.uuid4(),
        run_id=uuid.uuid4(),
    )
    result = tool.execute(context, WebSearchArgs(query="city不city"))
    assert result.ok and result.code == "WEB_SEARCH_OK"
    assert "http" not in result.model_visible_summary
    assert result.data["web_search"]["sites"][0] == "zhihu.com"
    assert "梗" in tool.description and "find_people" in tool.description


def test_group_reply_searches_unknown_meme_first(
    client: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.messaging import tiro_reply

    provider = CountingProvider()
    _use(monkeypatch, provider)
    calls: list[dict[str, Any]] = []
    real = tiro_reply.run_json_task

    def spy(system: str, payload: dict[str, Any], fake: Any, **kwargs: Any) -> Any:
        calls.append({"system": system, "payload": dict(payload), **kwargs})
        return real(system, payload, fake, **kwargs)

    monkeypatch.setattr(tiro_reply, "run_json_task", spy)
    owner, member, _, _community_id, room_id = messaging_fixture(client, db)
    sent = client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=member,
        json={
            "client_message_id": str(uuid.uuid4()),
            "content": "@Tiro city不city是什么梗",
        },
    )
    assert sent.headers["X-Tiros-Reply"] == "queued"
    assert provider.calls == ["city不city"]
    decide, reply = calls[-2], calls[-1]
    assert decide["timeout"] == tiro_reply.LOOKUP_DECIDE_TIMEOUT
    web = reply["payload"]["web"]
    assert "city不city" in web and "http" not in web and "zhihu.com" in web
    assert 4.0 <= reply["timeout"] <= tiro_reply.REPLY_TIMEOUT

    # Plain chat doesn't search.
    calls.clear()
    from datetime import timedelta

    from sqlmodel import select

    from app.messaging.models import CommunityMessage, utc_now

    for row in db.exec(
        select(CommunityMessage).where(CommunityMessage.kind == "TIROS_REPLY")
    ).all():
        row.created_at = utc_now() - timedelta(minutes=5)
        db.add(row)
    db.commit()
    client.post(
        f"/api/v1/rooms/{room_id}/messages",
        headers=owner,
        json={"client_message_id": str(uuid.uuid4()), "content": "@Tiro 今晚吃什么"},
    )
    assert provider.calls == ["city不city"]
    assert "web" not in calls[-1]["payload"]
