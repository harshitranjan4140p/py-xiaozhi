from __future__ import annotations

import asyncio
import base64
import ipaddress
import socket
from typing import Any
from urllib.parse import parse_qs, quote_plus, unquote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from scrapling import AsyncFetcher

MAX_PUBLIC_RESPONSE_BYTES = 4_000_000


class WebResearchService:
    """Free, no-key public search/extraction for Operator and Research."""

    def __init__(self) -> None:
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36 RenResearch/1.0"
            )
        }

    async def search(self, query: str, max_results: int = 6) -> dict[str, Any]:
        query = query.strip()
        if not query or len(query) > 500:
            raise ValueError("Search query must be between 1 and 500 characters")
        limit = max(1, min(max_results, 10))
        attempts = [
            (
                "DuckDuckGo HTML",
                f"https://html.duckduckgo.com/html/?q={quote_plus(query)}",
                self._parse_duckduckgo,
            ),
            (
                "Bing HTML",
                f"https://www.bing.com/search?q={quote_plus(query)}&count={limit}",
                self._parse_bing,
            ),
        ]
        failures: list[str] = []
        for provider, url, parser in attempts:
            try:
                body, headers, _, extractor = await self._get_public_scrapling(url)
                html = self._decode(body, headers)
                results = parser(html, limit)
                if results:
                    return {
                        "ok": True,
                        "query": query,
                        "provider": provider,
                        "extractor": extractor,
                        "results": results,
                    }
                failures.append(f"{provider}: no usable results")
            except Exception as exc:
                failures.append(f"{provider}: {exc}")
        raise RuntimeError("Public search failed: " + "; ".join(failures))

    async def extract(self, url: str, max_chars: int = 12_000) -> dict[str, Any]:
        first_error: Exception | None = None
        try:
            body, headers, final_url, extractor = await self._get_public_httpx(url)
            page = self._clean_page(body, headers, final_url, max_chars, extractor)
            if len(page["text"]) >= 200:
                return page
        except Exception as exc:
            first_error = exc

        try:
            body, headers, final_url, extractor = await self._get_public_scrapling(url)
            return self._clean_page(body, headers, final_url, max_chars, extractor)
        except Exception as exc:
            if first_error is not None:
                raise RuntimeError(
                    f"Public page extraction failed with both HTTP and adaptive fetchers: "
                    f"{first_error}; {exc}"
                ) from exc
            raise

    def _clean_page(
        self,
        body_bytes: bytes,
        headers: dict[str, str],
        final_url: str,
        max_chars: int,
        extractor: str,
    ) -> dict[str, Any]:
        content_type = headers.get("content-type", "").lower()
        if "text/html" not in content_type and "text/plain" not in content_type:
            raise ValueError(f"Unsupported public page type: {content_type or 'unknown'}")
        soup = BeautifulSoup(self._decode(body_bytes, headers), "html.parser")
        for node in soup(["script", "style", "noscript", "svg", "canvas", "form", "nav", "footer"]):
            node.decompose()
        title = " ".join((soup.title.get_text(" ", strip=True) if soup.title else final_url).split())
        body = soup.find("main") or soup.find("article") or soup.body or soup
        text = " ".join(body.get_text(" ", strip=True).split())
        limit = max(500, min(max_chars, 30_000))
        return {
            "ok": True,
            "url": final_url,
            "title": title[:300],
            "text": text[:limit],
            "truncated": len(text) > limit,
            "extractor": extractor,
        }

    async def collect(self, query: str, max_sources: int = 5) -> dict[str, Any]:
        search = await self.search(query, max_sources)
        results = search["results"][: max(1, min(max_sources, 6))]

        async def fetch(result: dict[str, str]) -> dict[str, Any]:
            try:
                page = await self.extract(result["url"], 8_000)
                return {**result, "title": page["title"] or result["title"], "text": page["text"]}
            except Exception as exc:
                return {**result, "text": "", "fetch_error": str(exc)}

        sources = await asyncio.gather(*(fetch(result) for result in results))
        return {
            "ok": True,
            "query": query,
            "instructions": "Synthesize only from these sources, cite each factual claim with its source URL, and state uncertainty.",
            "sources": sources,
            "citations": [{"title": source["title"], "url": source["url"]} for source in sources],
        }

    async def _get_public_httpx(
        self, url: str
    ) -> tuple[bytes, dict[str, str], str, str]:
        current = url.strip()
        async with httpx.AsyncClient(headers=self._headers, timeout=20) as client:
            for _ in range(4):
                await self._validate_public_url(current)
                async with client.stream(
                    "GET", current, follow_redirects=False
                ) as response:
                    headers = {
                        key.lower(): value for key, value in response.headers.items()
                    }
                    response_url = str(response.url)
                    if response.status_code not in {301, 302, 303, 307, 308}:
                        response.raise_for_status()
                        self._reject_oversized_content_length(headers)
                        body = bytearray()
                        async for chunk in response.aiter_bytes():
                            body.extend(chunk)
                            if len(body) > MAX_PUBLIC_RESPONSE_BYTES:
                                raise ValueError(
                                    "Public page exceeds the 4 MB extraction limit"
                                )
                        return bytes(body), headers, response_url, "httpx"
                    location = headers.get("location")
                    if not location:
                        break
                    current = urljoin(response_url, location)
        raise ValueError("Public page redirected too many times")

    async def _get_public_scrapling(
        self, url: str
    ) -> tuple[bytes, dict[str, str], str, str]:
        current = url.strip()
        for _ in range(4):
            await self._validate_public_url(current)
            response = await AsyncFetcher.get(
                current,
                follow_redirects=False,
                stealthy_headers=True,
                impersonate="chrome",
                timeout=20,
                retries=2,
            )
            status = int(response.status)
            response_url = str(response.url)
            headers = {str(key).lower(): str(value) for key, value in response.headers.items()}
            if status not in {301, 302, 303, 307, 308}:
                if status >= 400:
                    raise RuntimeError(f"Public page returned HTTP {status}")
                self._reject_oversized_content_length(headers)
                body = bytes(response.body)
                if len(body) > MAX_PUBLIC_RESPONSE_BYTES:
                    raise ValueError("Public page exceeds the 4 MB extraction limit")
                return body, headers, response_url, "Scrapling Fetcher"
            location = headers.get("location")
            if not location:
                break
            current = urljoin(response_url, location)
        raise ValueError("Public page redirected too many times")

    @staticmethod
    def _reject_oversized_content_length(headers: dict[str, str]) -> None:
        try:
            content_length = int(headers.get("content-length", "0"))
        except ValueError:
            return
        if content_length > MAX_PUBLIC_RESPONSE_BYTES:
            raise ValueError("Public page exceeds the 4 MB extraction limit")

    @staticmethod
    def _decode(body: bytes, headers: dict[str, str]) -> str:
        content_type = headers.get("content-type", "")
        charset = "utf-8"
        for part in content_type.split(";")[1:]:
            key, _, value = part.strip().partition("=")
            if key.lower() == "charset" and value:
                charset = value.strip(" '\"")
                break
        try:
            return body.decode(charset, errors="replace")
        except LookupError:
            return body.decode("utf-8", errors="replace")

    @staticmethod
    async def _validate_public_url(url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Research URLs must use public http or https")
        if parsed.username or parsed.password:
            raise ValueError("Credential-bearing URLs are blocked")
        host = parsed.hostname.lower()
        if host == "localhost" or host.endswith(".local"):
            raise ValueError("Local network URLs are blocked")
        try:
            addresses = await asyncio.to_thread(
                socket.getaddrinfo, host, parsed.port or (443 if parsed.scheme == "https" else 80)
            )
        except socket.gaierror as exc:
            raise ValueError("Research host could not be resolved") from exc
        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])
            if not ip.is_global:
                raise ValueError("Private, loopback, and link-local URLs are blocked")

    @staticmethod
    def _parse_duckduckgo(html: str, limit: int) -> list[dict[str, str]]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, str]] = []
        for row in soup.select(".result"):
            anchor = row.select_one("a.result__a")
            if anchor is None:
                continue
            target = str(anchor.get("href") or "")
            parsed = urlparse(target)
            if parsed.path.startswith("/l/"):
                target = unquote(parse_qs(parsed.query).get("uddg", [target])[0])
            if not target.startswith(("http://", "https://")):
                continue
            snippet = row.select_one(".result__snippet")
            results.append(
                {
                    "title": " ".join(anchor.get_text(" ", strip=True).split())[:300],
                    "url": target,
                    "snippet": " ".join(snippet.get_text(" ", strip=True).split())[:600] if snippet else "",
                }
            )
            if len(results) >= limit:
                break
        return results

    @staticmethod
    def _parse_bing(html: str, limit: int) -> list[dict[str, str]]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, str]] = []
        for row in soup.select("li.b_algo"):
            anchor = row.select_one("h2 a")
            if anchor is None:
                continue
            target = WebResearchService._normalize_bing_target(
                str(anchor.get("href") or "")
            )
            if not target.startswith(("http://", "https://")):
                continue
            snippet = row.select_one(".b_caption p")
            results.append(
                {
                    "title": " ".join(anchor.get_text(" ", strip=True).split())[:300],
                    "url": target,
                    "snippet": " ".join(snippet.get_text(" ", strip=True).split())[:600] if snippet else "",
                }
            )
            if len(results) >= limit:
                break
        return results

    @staticmethod
    def _normalize_bing_target(target: str) -> str:
        """Decode Bing's `ck/a` wrapper so extraction reaches the real source."""

        parsed = urlparse(target)
        host = (parsed.hostname or "").lower()
        if host not in {"bing.com", "www.bing.com"} or not parsed.path.startswith(
            "/ck/"
        ):
            return target
        encoded = parse_qs(parsed.query).get("u", [""])[0]
        if encoded.startswith("a1"):
            encoded = encoded[2:]
        if not encoded:
            return ""
        try:
            padded = encoded + "=" * (-len(encoded) % 4)
            decoded = base64.urlsafe_b64decode(padded).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return ""
        return decoded if decoded.startswith(("http://", "https://")) else ""
