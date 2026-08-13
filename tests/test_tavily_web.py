import json

import pytest

from src.mcp.tools.web_access.tavily import TavilyService


class _Store:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value


def test_tavily_service_reports_unconfigured_without_a_key():
    assert TavilyService(_Store()).configured is False


@pytest.mark.asyncio
async def test_empty_xiaozhi_query_recovers_recent_spoken_request(monkeypatch):
    from src.mcp.tools.web_access.service import remember_user_request, search_web

    class FakeTavily:
        configured = True

        async def search(self, args):
            return json.dumps({"provider": "test", "query": args["query"]})

    monkeypatch.setattr(
        "src.mcp.tools.web_access.tavily.TavilyService", FakeTavily
    )
    remember_user_request("search for today's technology news")

    result = json.loads(await search_web({"query": "", "max_results": 2}))

    assert result["query"] == "search for today's technology news"


@pytest.mark.asyncio
async def test_tavily_search_returns_bounded_source_data(monkeypatch):
    service = TavilyService(_Store("tvly-test-key-that-is-never-returned"))

    async def fake_post(endpoint, payload, *, total_timeout):
        assert endpoint == "search"
        assert "safe_search" not in payload
        assert total_timeout == 28
        return {
            "results": [
                {
                    "title": "Official result",
                    "url": "https://example.com",
                    "content": "A current answer",
                    "score": 0.9,
                    "published_date": "2026-08-13",
                }
            ],
            "usage": {"credits": 1},
        }

    monkeypatch.setattr(service, "_post", fake_post)
    result = json.loads(
        await service.search(
            {"query": "current information", "search_type": "news", "max_results": 5}
        )
    )

    assert result["provider"] == "Tavily"
    assert result["results"][0]["url"] == "https://example.com"
    assert "tvly-test" not in json.dumps(result)
