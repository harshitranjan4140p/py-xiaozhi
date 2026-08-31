from __future__ import annotations

import base64
import json
from datetime import UTC, datetime

import httpx
import pytest

from ren_core.github_research import GitHubResearchService


def _repo(name: str = "example/agent", *, stars: int = 5000) -> dict[str, object]:
    return {
        "full_name": name,
        "html_url": f"https://github.com/{name}",
        "description": "A maintained desktop agent",
        "stargazers_count": stars,
        "forks_count": 600,
        "open_issues_count": 12,
        "language": "Python",
        "license": {"spdx_id": "MIT"},
        "topics": ["agents", "desktop"],
        "pushed_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "archived": False,
    }


@pytest.mark.asyncio
async def test_github_search_uses_quality_qualifiers_and_explainable_score() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/search/repositories"
        query = request.url.params["q"]
        assert "stars:>=1000" in query
        assert "archived:false" in query
        assert "in:name,description,topics" in query
        assert 'language:"Python"' in query
        return httpx.Response(
            200,
            headers={"x-ratelimit-remaining": "9"},
            json={"total_count": 1, "incomplete_results": False, "items": [_repo()]},
        )

    client = httpx.AsyncClient(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    )
    service = GitHubResearchService(client)
    result = await service.search("desktop agent", min_stars=1000, language="Python")
    assert result["repositories"][0]["license"] == "MIT"
    assert result["repositories"][0]["adoption_score"] > 80
    assert "Stars are a discovery signal" in result["scoring"]
    assert result["rate_limit_remaining"] == 9
    await client.aclose()


@pytest.mark.asyncio
async def test_github_search_relaxes_over_specific_natural_query() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        query = request.url.params["q"]
        seen.append(query)
        items = [_repo("microsoft/UFO")] if query.startswith("windows agent automation ") else []
        return httpx.Response(
            200,
            json={"total_count": len(items), "incomplete_results": False, "items": items},
        )

    client = httpx.AsyncClient(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    )
    service = GitHubResearchService(client)
    result = await service.search("windows desktop agent ui automation", min_stars=1000)
    assert len(seen) == 2
    assert result["query_relaxed"] is True
    assert result["effective_query"] == "windows agent automation"
    assert result["repositories"][0]["name"] == "microsoft/UFO"
    await client.aclose()


@pytest.mark.asyncio
async def test_github_inspect_returns_readme_release_and_adoption_risks() -> None:
    encoded = base64.b64encode(b"# Agent\nUse semantic UI first.").decode()

    def handler(request: httpx.Request) -> httpx.Response:
        suffix = request.url.path
        if suffix == "/repos/example/agent":
            return httpx.Response(200, json=_repo())
        if suffix.endswith("/readme"):
            return httpx.Response(200, json={"content": encoded})
        if suffix.endswith("/releases/latest"):
            return httpx.Response(
                200,
                json={
                    "tag_name": "v2.0.0",
                    "name": "Stable",
                    "published_at": "2026-08-20T00:00:00Z",
                    "prerelease": False,
                    "html_url": "https://github.com/example/agent/releases/tag/v2.0.0",
                },
            )
        if suffix.endswith("/languages"):
            return httpx.Response(200, json={"Python": 1000})
        return httpx.Response(404, json={"message": "Not Found"})

    client = httpx.AsyncClient(
        base_url="https://api.github.com", transport=httpx.MockTransport(handler)
    )
    service = GitHubResearchService(client)
    result = await service.inspect("https://github.com/example/agent")
    assert result["repository"]["name"] == "example/agent"
    assert result["latest_release"]["tag"] == "v2.0.0"
    assert result["languages"] == {"Python": 1000}
    assert "semantic UI" in result["readme"]
    assert result["adoption_risks"] == []
    await client.aclose()


@pytest.mark.asyncio
async def test_github_inspect_rejects_non_repository_input() -> None:
    client = httpx.AsyncClient(
        base_url="https://api.github.com",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(500, text=json.dumps({"message": "unexpected"}))
        ),
    )
    service = GitHubResearchService(client)
    with pytest.raises(ValueError, match="owner/name"):
        await service.inspect("not a repository")
    await client.aclose()
