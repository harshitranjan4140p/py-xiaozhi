from __future__ import annotations

import asyncio
import base64
import math
import os
import re
from datetime import UTC, datetime
from typing import Any

import httpx


_REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_PERMISSIVE_LICENSES = {
    "0BSD",
    "Apache-2.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "ISC",
    "MIT",
    "Unlicense",
}
_COPYLEFT_LICENSES = {"AGPL-3.0", "GPL-2.0", "GPL-3.0", "LGPL-2.1", "LGPL-3.0"}


class GitHubResearchService:
    """Public GitHub intelligence with bounded, explainable adoption scoring."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        token = os.environ.get("REN_GITHUB_TOKEN", "").strip()
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "Ren-AI-GitHub-Research/1.0",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url="https://api.github.com",
            headers=headers,
            timeout=20,
            follow_redirects=False,
        )

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def search(
        self,
        query: str,
        *,
        min_stars: int = 100,
        language: str = "",
        license_id: str = "",
        limit: int = 10,
    ) -> dict[str, Any]:
        query = " ".join(query.split())
        if not query or len(query) > 300:
            raise ValueError("GitHub query must be between 1 and 300 characters")
        minimum = max(0, min(int(min_stars), 10_000_000))
        count = max(1, min(int(limit), 20))
        words = query.split()
        candidate_queries = [query]
        if ":" not in query:
            # GitHub ANDs unquoted words. Natural descriptions can therefore be
            # over-specific. First retain the platform, an explicit agent noun,
            # and the requested capability; then try one short leading phrase.
            if len(words) >= 4:
                anchors = [words[0]]
                agent_word = next(
                    (word for word in words[1:-1] if word.casefold() in {"agent", "agents"}),
                    None,
                )
                anchors.append(agent_word or words[-2])
                anchors.append(words[-1])
                anchored = " ".join(dict.fromkeys(anchors))
                if anchored not in candidate_queries:
                    candidate_queries.append(anchored)
            for size in range(min(3, len(words) - 1), max(1, min(3, len(words) - 1) - 1), -1):
                relaxed = " ".join(words[:size])
                if relaxed and relaxed not in candidate_queries:
                    candidate_queries.append(relaxed)
        response: httpx.Response | None = None
        body: dict[str, Any] = {}
        effective_query = query
        qualifiers: list[str] = []
        for candidate in candidate_queries:
            qualifiers = [
                candidate,
                "in:name,description,topics",
                f"stars:>={minimum}",
                "archived:false",
            ]
            if language.strip():
                qualifiers.append(f'language:"{language.strip()[:50]}"')
            if license_id.strip():
                qualifiers.append(f"license:{license_id.strip()[:50]}")
            response = await self._client.get(
                "/search/repositories",
                params={"q": " ".join(qualifiers), "per_page": count},
            )
            self._raise_api_error(response)
            body = response.json()
            effective_query = candidate
            if body.get("items") or len(candidate_queries) == 1:
                break
        assert response is not None
        repositories = [self._normalize_repo(item) for item in body.get("items", [])[:count]]
        repositories.sort(key=lambda item: (item["adoption_score"], item["stars"]), reverse=True)
        return {
            "ok": True,
            "query": query,
            "effective_query": effective_query,
            "query_relaxed": effective_query != query,
            "github_query": " ".join(qualifiers),
            "total_count": int(body.get("total_count", 0)),
            "incomplete_results": bool(body.get("incomplete_results", False)),
            "repositories": repositories,
            "scoring": (
                "0-100 heuristic: popularity 30, recent maintenance 30, license clarity 20, "
                "community adoption 15, non-archived 5. Stars are a discovery signal, not proof of fit."
            ),
            "rate_limit_remaining": self._rate_limit(response),
        }

    async def inspect(self, repository: str, *, readme_max_chars: int = 12_000) -> dict[str, Any]:
        repository = repository.strip().removesuffix(".git")
        if repository.startswith("https://github.com/"):
            repository = repository[len("https://github.com/") :].strip("/")
        if not _REPOSITORY.fullmatch(repository):
            raise ValueError("Repository must be an owner/name pair or public GitHub repository URL")
        path = f"/repos/{repository}"
        repo_response, readme_response, release_response, languages_response = await asyncio.gather(
            self._client.get(path),
            self._client.get(f"{path}/readme"),
            self._client.get(f"{path}/releases/latest"),
            self._client.get(f"{path}/languages"),
        )
        self._raise_api_error(repo_response)
        repo = self._normalize_repo(repo_response.json())
        readme = ""
        if readme_response.status_code == 200:
            encoded = str(readme_response.json().get("content", "")).replace("\n", "")
            try:
                readme = base64.b64decode(encoded, validate=False).decode("utf-8", errors="replace")
            except (ValueError, TypeError):
                readme = ""
        elif readme_response.status_code not in {403, 404}:
            self._raise_api_error(readme_response)
        release: dict[str, Any] | None = None
        if release_response.status_code == 200:
            raw_release = release_response.json()
            release = {
                "tag": raw_release.get("tag_name"),
                "name": raw_release.get("name"),
                "published_at": raw_release.get("published_at"),
                "prerelease": bool(raw_release.get("prerelease", False)),
                "url": raw_release.get("html_url"),
            }
        elif release_response.status_code not in {403, 404}:
            self._raise_api_error(release_response)
        languages: dict[str, int] = {}
        if languages_response.status_code == 200:
            languages = {
                str(name): int(bytes_count)
                for name, bytes_count in languages_response.json().items()
            }
        elif languages_response.status_code not in {403, 404}:
            self._raise_api_error(languages_response)
        risks: list[str] = []
        if repo["archived"]:
            risks.append("Repository is archived")
        if repo["days_since_push"] is None or repo["days_since_push"] > 365:
            risks.append("No recent repository push within one year")
        if repo["license"] in {"Unknown", "NOASSERTION"}:
            risks.append("License needs manual verification")
        elif repo["license"] in _COPYLEFT_LICENSES:
            risks.append("Copyleft obligations need compatibility review before embedding")
        if not release:
            risks.append("No discoverable latest GitHub release")
        return {
            "ok": True,
            "repository": repo,
            "latest_release": release,
            "languages": languages,
            "readme": readme[: max(500, min(int(readme_max_chars), 30_000))],
            "readme_truncated": len(readme) > max(500, min(int(readme_max_chars), 30_000)),
            "adoption_risks": risks,
            "next_step": (
                "Review architecture, dependency weight, model/API requirements, license files, "
                "and a small integration spike before cloning or installing."
            ),
            "rate_limit_remaining": self._rate_limit(repo_response),
        }

    @staticmethod
    def _normalize_repo(item: dict[str, Any]) -> dict[str, Any]:
        stars = int(item.get("stargazers_count") or 0)
        forks = int(item.get("forks_count") or 0)
        pushed_at = item.get("pushed_at")
        days_since_push: int | None = None
        if pushed_at:
            try:
                pushed = datetime.fromisoformat(str(pushed_at).replace("Z", "+00:00"))
                days_since_push = max(0, (datetime.now(UTC) - pushed).days)
            except ValueError:
                pass
        license_data = item.get("license") or {}
        license_id = str(license_data.get("spdx_id") or "Unknown")
        popularity = min(30.0, math.log10(stars + 1) / 5.0 * 30.0)
        if days_since_push is None:
            freshness = 0.0
        elif days_since_push <= 30:
            freshness = 30.0
        elif days_since_push <= 90:
            freshness = 24.0
        elif days_since_push <= 180:
            freshness = 17.0
        elif days_since_push <= 365:
            freshness = 9.0
        else:
            freshness = 0.0
        if license_id in _PERMISSIVE_LICENSES:
            licensing = 20.0
        elif license_id in _COPYLEFT_LICENSES:
            licensing = 10.0
        elif license_id not in {"Unknown", "NOASSERTION"}:
            licensing = 14.0
        else:
            licensing = 2.0
        community = min(15.0, math.log10(forks + 1) / 4.0 * 15.0)
        archived = bool(item.get("archived", False))
        score = popularity + freshness + licensing + community + (0 if archived else 5)
        return {
            "name": item.get("full_name") or item.get("name"),
            "url": item.get("html_url"),
            "description": item.get("description") or "",
            "stars": stars,
            "forks": forks,
            "open_issues": int(item.get("open_issues_count") or 0),
            "language": item.get("language"),
            "license": license_id,
            "topics": list(item.get("topics") or [])[:20],
            "pushed_at": pushed_at,
            "days_since_push": days_since_push,
            "archived": archived,
            "adoption_score": round(max(0.0, min(100.0, score)), 1),
        }

    @staticmethod
    def _rate_limit(response: httpx.Response) -> int | None:
        value = response.headers.get("x-ratelimit-remaining")
        try:
            return int(value) if value is not None else None
        except ValueError:
            return None

    @staticmethod
    def _raise_api_error(response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        detail = ""
        try:
            detail = str(response.json().get("message") or "")
        except (ValueError, AttributeError):
            pass
        if response.status_code in {401, 403, 429}:
            raise RuntimeError(
                "GitHub API authentication or rate limit blocked the request"
                + (f": {detail}" if detail else "")
            )
        if response.status_code == 404:
            raise ValueError("Public GitHub repository was not found")
        raise RuntimeError(
            f"GitHub API returned HTTP {response.status_code}"
            + (f": {detail}" if detail else "")
        )
