"""No-key web search plus guarded public-page text extraction."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import aiohttp

from src.logging import get_logger

logger = get_logger()

_MAX_DOWNLOAD_BYTES = 1_000_000
_MAX_EXTRACTED_CHARS = 7_000
_ALLOWED_CONTENT_TYPES = (
    "text/",
    "application/json",
    "application/xml",
    "application/xhtml+xml",
)


class _ReadableTextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignored_depth = 0
        self._in_title = False
        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        tag = tag.lower()
        if tag in {"script", "style", "noscript", "svg", "template"}:
            self._ignored_depth += 1
        if tag == "title":
            self._in_title = True
        if not self._ignored_depth and tag in {
            "p",
            "br",
            "div",
            "article",
            "section",
            "li",
            "h1",
            "h2",
            "h3",
        }:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "title":
            self._in_title = False
        if tag in {"script", "style", "noscript", "svg", "template"}:
            self._ignored_depth = max(0, self._ignored_depth - 1)

    def handle_data(self, data: str) -> None:
        if self._ignored_depth:
            return
        clean = data.strip()
        if not clean:
            return
        if self._in_title:
            self.title_parts.append(clean)
        self.text_parts.append(clean)

    def result(self) -> tuple[str, str]:
        title = " ".join(self.title_parts)
        text = " ".join(self.text_parts)
        text = re.sub(r"[ \t\r\f\v]+", " ", text)
        text = re.sub(r"\n\s*\n+", "\n", text).strip()
        return title, text


async def search_web(args: dict[str, Any]) -> str:
    query = (args.get("query") or "").strip()
    if not query:
        raise ValueError("Search query cannot be empty")
    query = query[:400]
    max_results = int(args.get("max_results", 5))
    search_type = (args.get("search_type") or "text").strip().lower()

    def _search() -> list[dict[str, Any]]:
        from ddgs import DDGS

        client = DDGS(timeout=12)
        if search_type == "news":
            return list(client.news(query, max_results=max_results))
        return list(
            client.text(
                query,
                region="in-en",
                safesearch="moderate",
                max_results=max_results,
                backend="auto",
            )
        )

    try:
        raw_results = await asyncio.wait_for(asyncio.to_thread(_search), timeout=20)
    except TimeoutError as exc:
        raise RuntimeError("Web search timed out; please try again") from exc

    results = []
    for item in raw_results[:max_results]:
        results.append(
            {
                "title": item.get("title", ""),
                "url": item.get("href") or item.get("url") or "",
                "snippet": item.get("body") or item.get("description") or "",
                "source": item.get("source", ""),
                "published": item.get("date", ""),
            }
        )
    logger.info("Web search completed: query=%r results=%d", query, len(results))
    return json.dumps(
        {"query": query, "search_type": search_type, "results": results},
        ensure_ascii=False,
    )


async def read_web_page(args: dict[str, Any]) -> str:
    requested_url = (args.get("url") or "").strip()
    if not requested_url:
        raise ValueError("URL cannot be empty")

    timeout = aiohttp.ClientTimeout(total=18, connect=7, sock_read=10)
    headers = {
        "User-Agent": "RenAI/1.0 (personal voice assistant; public-page reader)",
        "Accept": "text/html,application/xhtml+xml,text/plain,application/json,application/xml",
    }
    current_url = requested_url
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        for _ in range(5):
            await _require_public_url(current_url)
            async with session.get(current_url, allow_redirects=False) as response:
                if 300 <= response.status < 400:
                    location = response.headers.get("Location")
                    if not location:
                        raise RuntimeError("Web page redirected without a destination")
                    current_url = urljoin(current_url, location)
                    continue
                response.raise_for_status()

                content_type = response.headers.get("Content-Type", "").lower()
                if not any(content_type.startswith(item) for item in _ALLOWED_CONTENT_TYPES):
                    raise ValueError(f"Unsupported web content type: {content_type}")

                body = bytearray()
                async for chunk in response.content.iter_chunked(32_768):
                    body.extend(chunk)
                    if len(body) > _MAX_DOWNLOAD_BYTES:
                        raise ValueError("Web page is too large to read safely")

                encoding = response.charset or "utf-8"
                try:
                    decoded = body.decode(encoding, errors="replace")
                except LookupError:
                    decoded = body.decode("utf-8", errors="replace")
                final_url = str(response.url)
                break
        else:
            raise RuntimeError("Too many web-page redirects")

    if "html" in content_type:
        parser = _ReadableTextParser()
        parser.feed(decoded)
        title, text = parser.result()
    else:
        title, text = "", decoded.strip()

    if not text:
        raise ValueError("The web page did not contain readable text")
    truncated = len(text) > _MAX_EXTRACTED_CHARS
    text = text[:_MAX_EXTRACTED_CHARS]
    logger.info("Public web page read: %s chars=%d", final_url, len(text))
    return json.dumps(
        {
            "url": final_url,
            "title": title,
            "text": text,
            "truncated": truncated,
        },
        ensure_ascii=False,
    )


async def _require_public_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only http and https web pages are allowed")
    if parsed.username or parsed.password:
        raise ValueError("URLs containing credentials are not allowed")
    host = parsed.hostname
    if not host:
        raise ValueError("URL is missing a hostname")
    lowered = host.rstrip(".").casefold()
    if lowered == "localhost" or lowered.endswith(".localhost"):
        raise ValueError("Local and private network addresses are blocked")

    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    loop = asyncio.get_running_loop()
    try:
        addresses = await loop.getaddrinfo(
            host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
        )
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve web hostname: {host}") from exc
    if not addresses:
        raise ValueError(f"Could not resolve web hostname: {host}")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if not ip.is_global:
            raise ValueError("Local and private network addresses are blocked")
