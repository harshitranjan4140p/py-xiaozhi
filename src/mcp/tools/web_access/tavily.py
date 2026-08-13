"""Tavily-backed search and rendered public-page extraction.

The API key is kept in Windows Credential Manager.  It is never written to
the project configuration or included in logs/tool results.
"""

from __future__ import annotations

import json
import os
from typing import Any

import aiohttp

from src.logging import get_logger

logger = get_logger()

_CREDENTIAL_TARGET = "RenAI.Tavily.APIKey"
_API_ROOT = "https://api.tavily.com"
_MAX_CONTENT_CHARS = 12_000


class TavilyNotConfigured(RuntimeError):
    """Raised when no Tavily credential is available."""


class WindowsTavilyCredentialStore:
    """Store the Tavily key in the Windows OS credential vault."""

    def set(self, api_key: str) -> None:
        if os.name != "nt":
            raise RuntimeError("Secure Tavily setup currently requires Windows")
        import win32cred

        normalized = "".join(str(api_key or "").split())
        if not normalized.startswith("tvly-") or len(normalized) < 20:
            raise ValueError("Enter a valid Tavily API key beginning with tvly-")
        win32cred.CredWrite(
            {
                "Type": win32cred.CRED_TYPE_GENERIC,
                "TargetName": _CREDENTIAL_TARGET,
                "UserName": "tavily",
                "CredentialBlob": normalized,
                "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                "Comment": "Tavily web access for Ren AI",
            },
            0,
        )

    def get(self) -> str | None:
        environment_key = "".join(os.environ.get("TAVILY_API_KEY", "").split())
        if environment_key:
            return environment_key
        if os.name != "nt":
            return None
        import pywintypes
        import win32cred

        try:
            credential = win32cred.CredRead(
                _CREDENTIAL_TARGET, win32cred.CRED_TYPE_GENERIC
            )
        except pywintypes.error:
            return None
        blob = credential.get("CredentialBlob", b"")
        value = blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)
        value = "".join(value.split())
        return value or None

    def delete(self) -> bool:
        if os.name != "nt":
            return False
        import pywintypes
        import win32cred

        try:
            win32cred.CredDelete(_CREDENTIAL_TARGET, win32cred.CRED_TYPE_GENERIC)
            return True
        except pywintypes.error:
            return False


class TavilyService:
    def __init__(self, store: WindowsTavilyCredentialStore | None = None) -> None:
        self._store = store or WindowsTavilyCredentialStore()

    @property
    def configured(self) -> bool:
        return bool(self._store.get())

    async def search(self, args: dict[str, Any]) -> str:
        query = str(args.get("query") or "").strip()
        if not query:
            raise ValueError("Search query cannot be empty")
        query = query[:400]
        max_results = max(1, min(int(args.get("max_results", 5)), 8))
        search_type = str(args.get("search_type") or "text").strip().casefold()
        topic = "news" if search_type == "news" else "general"
        payload: dict[str, Any] = {
            "query": query,
            "topic": topic,
            "search_depth": "basic",
            "max_results": max_results,
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
            "include_favicon": False,
            "include_usage": True,
        }
        response = await self._post("search", payload, total_timeout=28)
        results = []
        for item in response.get("results", [])[:max_results]:
            if not isinstance(item, dict):
                continue
            results.append(
                {
                    "title": item.get("title", ""),
                    "url": item.get("url", ""),
                    "snippet": item.get("content", ""),
                    "score": item.get("score"),
                    "published": item.get("published_date", ""),
                }
            )
        logger.info("Tavily search completed: results=%d", len(results))
        return json.dumps(
            {
                "provider": "Tavily",
                "query": query,
                "search_type": search_type,
                "results": results,
                "usage": response.get("usage"),
            },
            ensure_ascii=False,
        )

    async def extract(self, args: dict[str, Any]) -> str:
        from .service import _require_public_url

        url = str(args.get("url") or "").strip()
        if not url:
            raise ValueError("URL cannot be empty")
        await _require_public_url(url)
        response = await self._post(
            "extract",
            {
                "urls": url,
                "extract_depth": "advanced",
                "format": "markdown",
                "include_images": False,
                "include_favicon": False,
                "include_usage": True,
            },
            total_timeout=45,
        )
        results = response.get("results") or []
        if not results or not isinstance(results[0], dict):
            raise RuntimeError(
                "Tavily could not extract readable content from this page"
            )
        result = results[0]
        content = str(result.get("raw_content") or "").strip()
        if not content:
            raise RuntimeError("Tavily returned an empty page extraction")
        truncated = len(content) > _MAX_CONTENT_CHARS
        logger.info("Tavily rendered-page extraction completed: chars=%d", len(content))
        return json.dumps(
            {
                "provider": "Tavily advanced extract",
                "url": result.get("url") or url,
                "text": content[:_MAX_CONTENT_CHARS],
                "truncated": truncated,
                "usage": response.get("usage"),
            },
            ensure_ascii=False,
        )

    async def _post(
        self, endpoint: str, payload: dict[str, Any], *, total_timeout: int
    ) -> dict[str, Any]:
        api_key = self._store.get()
        if not api_key:
            raise TavilyNotConfigured("Tavily is not configured")
        timeout = aiohttp.ClientTimeout(total=total_timeout, connect=8, sock_read=35)
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "RenAI/1.0",
        }
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.post(
                f"{_API_ROOT}/{endpoint}", json=payload
            ) as response:
                if response.status == 401:
                    raise RuntimeError(
                        "Tavily rejected the stored credential; run setupTavily.bat again"
                    )
                if response.status == 403:
                    raise RuntimeError(
                        "The current Tavily plan does not permit this request"
                    )
                if response.status == 429:
                    raise RuntimeError(
                        "Tavily rate or monthly credit limit was reached"
                    )
                response.raise_for_status()
                data = await response.json(content_type=None)
        if not isinstance(data, dict):
            raise RuntimeError("Tavily returned an unexpected response")
        return data
