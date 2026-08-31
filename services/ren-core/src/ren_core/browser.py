from __future__ import annotations

import asyncio
import importlib.util
import os
import re
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urlparse


_INDIA_HOME_PAGES = {
    "amazon": "https://www.amazon.in/",
    "amazon india": "https://www.amazon.in/",
    "flipkart": "https://www.flipkart.com/",
    "github": "https://github.com/",
    "google": "https://www.google.co.in/",
    "google india": "https://www.google.co.in/",
    "irctc": "https://www.irctc.co.in/",
    "myntra": "https://www.myntra.com/",
    "swiggy": "https://www.swiggy.com/",
    "youtube": "https://www.youtube.com/",
    "youtube music": "https://music.youtube.com/",
    "yt music": "https://music.youtube.com/",
    "spotify": "https://open.spotify.com/",
    "zomato": "https://www.zomato.com/india",
}

_HOST_LIKE = re.compile(
    r"^(?:www\.)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,}(?::\d+)?(?:[/#?].*)?$",
    re.IGNORECASE,
)


class BrowserController:
    """A visible browser session using only Ren's dedicated persistent profile."""

    locale = "en-IN"
    timezone_id = "Asia/Kolkata"

    def __init__(self, profile_dir: Path) -> None:
        self.profile_dir = profile_dir.resolve()
        self._playwright: Any = None
        self._context: Any = None
        self._page: Any = None
        self._state_lock = asyncio.Lock()
        self._action_lock = asyncio.Lock()
        self._engine = "stopped"
        self._last_error = ""
        self._snapshot_generation = 0
        self._active_snapshot = 0

    @property
    def status(self) -> dict[str, Any]:
        channels = self._installed_channels()
        return {
            "available": importlib.util.find_spec("playwright") is not None and bool(channels),
            "installed_channels": channels,
            "running": self._context is not None,
            "engine": self._engine,
            "profile": str(self.profile_dir),
            "isolation": "dedicated-persistent-profile",
            "locale": self.locale,
            "timezone": self.timezone_id,
            "last_error": self._last_error,
        }

    async def navigate(self, destination: str) -> dict[str, Any]:
        resolved = self.resolve_destination(destination)
        async with self._action_lock:
            page = await self._ensure_page()
            previous_url = str(getattr(page, "url", "") or "")
            response = None
            warning = ""
            try:
                response = await page.goto(
                    resolved["url"], wait_until="domcontentloaded", timeout=45_000
                )
            except Exception as exc:
                # Modern shopping/search pages often keep background requests alive
                # beyond Playwright's navigation timeout. If the requested page is
                # visibly open, preserve the usable result instead of reporting a
                # false failure to Operator.
                current_url = str(getattr(page, "url", "") or "")
                if self._navigation_became_visible(
                    previous_url, current_url, resolved["url"]
                ):
                    warning = f"Page opened but did not settle before timeout: {type(exc).__name__}"
                else:
                    self._last_error = f"{type(exc).__name__}: {exc}"
                    raise RuntimeError(
                        f"Ren Browser could not open {resolved['url']}: {exc}"
                    ) from exc

            page = await self._active_page(page)
            await self._settle(page)
            await page.bring_to_front()
            self._invalidate_snapshot()
            self._last_error = ""
            return {
                "ok": True,
                "requested": destination.strip(),
                "resolved_as": resolved["kind"],
                "query": resolved.get("query", ""),
                "url": str(page.url),
                "title": await self._title(page),
                "status": getattr(response, "status", None) if response else None,
                "visible": True,
                "isolated_profile": True,
                "warning": warning,
                "next_step": "Take a fresh browser snapshot before clicking or typing.",
            }

    async def snapshot(
        self, max_text_chars: int = 6_000, max_elements: int = 60
    ) -> dict[str, Any]:
        max_chars = max(500, min(max_text_chars, 10_000))
        element_limit = max(1, min(max_elements, 100))
        async with self._action_lock:
            page = await self._ensure_page()
            page = await self._active_page(page)
            await self._settle(page)
            self._invalidate_snapshot()
            snapshot_id = self._snapshot_generation + 1
            observed: dict[str, Any] | None = None
            observation_error: Exception | None = None
            for attempt in range(4):
                page = await self._active_page(page)
                await self._settle(page)
                try:
                    observed = await page.evaluate(
                        r"""
                ({ snapshotId, maxChars, maxElements }) => {
                  const selector = [
                    'a[href]', 'button', 'input:not([type="hidden"])', 'textarea', 'select',
                    '[role="button"]', '[role="link"]', '[role="textbox"]',
                    '[contenteditable="true"]'
                  ].join(',');
                  const visible = element => {
                    const style = getComputedStyle(element);
                    const rect = element.getBoundingClientRect();
                    return style.visibility !== 'hidden' && style.display !== 'none' &&
                           Number(style.opacity || 1) > 0 && !element.disabled &&
                           rect.width > 2 && rect.height > 2 && rect.bottom >= 0 && rect.right >= 0 &&
                           rect.top <= innerHeight && rect.left <= innerWidth;
                  };
                  const labelFor = element => {
                    const aria = element.getAttribute('aria-label') || '';
                    if (aria) return aria;
                    const labelledBy = element.getAttribute('aria-labelledby');
                    if (labelledBy) {
                      const labelled = labelledBy.split(/\s+/).map(id => document.getElementById(id)?.innerText || '').join(' ').trim();
                      if (labelled) return labelled;
                    }
                    if (element.id) {
                      const explicit = document.querySelector(`label[for="${CSS.escape(element.id)}"]`);
                      if (explicit?.innerText) return explicit.innerText;
                    }
                    return element.getAttribute('name') || element.getAttribute('title') || '';
                  };
                  document.querySelectorAll('[data-ren-ref]').forEach(e => e.removeAttribute('data-ren-ref'));
                  const elements = Array.from(document.querySelectorAll(selector)).filter(visible).slice(0, maxElements);
                  const controls = elements.map((element, index) => {
                    const ref = `s${snapshotId}-e${index + 1}`;
                    element.setAttribute('data-ren-ref', ref);
                    const rect = element.getBoundingClientRect();
                    return {
                      ref,
                      tag: element.tagName.toLowerCase(),
                      role: element.getAttribute('role') || '',
                      type: element.getAttribute('type') || '',
                      name: labelFor(element).replace(/\s+/g, ' ').trim().slice(0, 180),
                      text: (element.innerText || element.value || element.placeholder || element.title || '')
                            .replace(/\s+/g, ' ').trim().slice(0, 180),
                      href: (element.href || '').slice(0, 240),
                      bounds: {
                        x: Math.round(rect.left + screenX + Math.max(0, (outerWidth - innerWidth) / 2)),
                        y: Math.round(rect.top + screenY + Math.max(0, outerHeight - innerHeight - (outerWidth - innerWidth) / 2)),
                        width: Math.round(rect.width), height: Math.round(rect.height)
                      }
                    };
                  });
                  const text = (document.body?.innerText || document.documentElement?.innerText || '')
                    .replace(/\s+/g, ' ').trim().slice(0, maxChars);
                  return { controls, text };
                }
                """,
                        {
                            "snapshotId": snapshot_id,
                            "maxChars": max_chars,
                            "maxElements": element_limit,
                        },
                    )
                    if (
                        not (observed or {}).get("controls")
                        and not str((observed or {}).get("text") or "").strip()
                        and attempt < 3
                    ):
                        # A navigation event can fire before an app-like home page
                        # hydrates its body. An immediate empty snapshot makes the
                        # model conclude that controls do not exist, so briefly
                        # re-observe before accepting an actually blank document.
                        try:
                            await page.wait_for_timeout(400 * (attempt + 1))
                        except Exception:
                            pass
                        continue
                    observation_error = None
                    break
                except Exception as exc:
                    # Retail/search pages commonly perform one or more client-side
                    # redirects after DOMContentLoaded, which destroys the current
                    # execution context. Re-observe the final rendered page.
                    observation_error = exc
                    if attempt < 3:
                        try:
                            await page.wait_for_timeout(400 * (attempt + 1))
                        except Exception:
                            pass
            if observation_error is not None or observed is None:
                self._last_error = (
                    f"{type(observation_error).__name__}: {observation_error}"
                    if observation_error is not None
                    else "Browser page returned no observation"
                )
                raise RuntimeError(
                    "Ren Browser could not inspect the page because it kept navigating; "
                    "retry the snapshot once the visible page finishes loading."
                ) from observation_error
            self._snapshot_generation = snapshot_id
            self._active_snapshot = snapshot_id
            self._last_error = ""
            controls = list((observed or {}).get("controls") or [])[:element_limit]
            return {
                "ok": True,
                "snapshot_id": snapshot_id,
                "url": str(page.url),
                "title": await self._title(page),
                "text": str((observed or {}).get("text") or ""),
                "elements": controls,
                "element_count": len(controls),
                "element_limit": element_limit,
                "isolated_profile": True,
                "next_step": "Use only references from this snapshot; take another snapshot after the page changes.",
            }

    async def click(self, ref: str) -> dict[str, Any]:
        safe_ref = self._current_ref(ref)
        async with self._action_lock:
            page = await self._ensure_page()
            locator = page.locator(f'[data-ren-ref="{safe_ref}"]')
            if await locator.count() != 1:
                raise LookupError("Browser target is stale; take a new snapshot")
            await locator.scroll_into_view_if_needed(timeout=5_000)
            await locator.click(timeout=15_000)
            page = await self._active_page(page)
            await self._settle(page)
            self._invalidate_snapshot()
            return {
                "ok": True,
                "action": "clicked",
                "ref": safe_ref,
                "url": str(page.url),
                "title": await self._title(page),
                "page_changed": True,
                "next_step": "Take a fresh browser snapshot before the next action.",
            }

    async def type_text(self, ref: str, text: str, submit: bool = False) -> dict[str, Any]:
        if len(text) > 20_000:
            raise ValueError("Text is too long for one browser action")
        safe_ref = self._current_ref(ref)
        async with self._action_lock:
            page = await self._ensure_page()
            locator = page.locator(f'[data-ren-ref="{safe_ref}"]')
            if await locator.count() != 1:
                raise LookupError("Browser target is stale; take a new snapshot")
            await locator.scroll_into_view_if_needed(timeout=5_000)
            try:
                await locator.fill(text, timeout=15_000)
            except Exception:
                # Some rendered search boxes expose a textbox role or
                # contenteditable surface that cannot use fill(). Keyboard input
                # is a reliable fallback while remaining inside Ren's own page.
                await locator.click(timeout=10_000)
                await locator.press("Control+A")
                await locator.type(text, delay=8, timeout=20_000)
            if submit:
                await locator.press("Enter")
                page = await self._active_page(page)
                await self._settle(page)
            self._invalidate_snapshot()
            return {
                "ok": True,
                "action": "typed-and-submitted" if submit else "typed",
                "ref": safe_ref,
                "characters": len(text),
                "submitted": submit,
                "url": str(page.url),
                "title": await self._title(page),
                "next_step": (
                    "Take a fresh browser snapshot before the next action."
                    if submit
                    else "Take a fresh browser snapshot to observe suggestions or continue."
                ),
            }

    async def go_back(self) -> dict[str, Any]:
        async with self._action_lock:
            page = await self._ensure_page()
            response = await page.go_back(wait_until="domcontentloaded", timeout=30_000)
            await self._settle(page)
            self._invalidate_snapshot()
            return {
                "ok": True,
                "action": "back",
                "url": str(page.url),
                "title": await self._title(page),
                "status": getattr(response, "status", None) if response else None,
                "next_step": "Take a fresh browser snapshot before clicking or typing.",
            }

    async def close(self) -> None:
        async with self._action_lock:
            async with self._state_lock:
                context, playwright = self._context, self._playwright
                self._context = self._page = self._playwright = None
                self._engine = "stopped"
                self._invalidate_snapshot()
            if context is not None:
                try:
                    await context.close()
                except Exception:
                    pass
            if playwright is not None:
                try:
                    await playwright.stop()
                except Exception:
                    pass

    @classmethod
    def resolve_destination(cls, destination: str) -> dict[str, str]:
        requested = " ".join(str(destination).strip().split())
        if not requested:
            raise ValueError("A browser destination or search query is required")

        if _HOST_LIKE.fullmatch(requested):
            return {"url": f"https://{requested}", "kind": "website", "query": ""}

        parsed = urlparse(requested)
        if parsed.scheme:
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ValueError("Browser URLs must use http or https")
            return {"url": requested, "kind": "explicit-url", "query": ""}

        lowered = requested.casefold().strip(" .!?")
        if re.fullmatch(
            r"(?:please\s+)?open(?:\s+up)?\s+(?:a\s+|the\s+)?browser",
            lowered,
        ):
            return {
                "url": "https://www.bing.com/?cc=IN&setlang=en-IN",
                "kind": "india-browser-home",
                "query": "",
            }
        lowered = re.sub(
            r"^(?:please\s+)?open(?:\s+up)?\s+(?:a\s+|the\s+)?browser(?:\s+(?:and|to))?\s*",
            "",
            lowered,
        ).strip(" .!?")
        simplified = re.sub(
            r"^(?:please\s+)?(?:open(?:\s+up)?|go\s+to|visit|launch)\s+(?:(?:a|the)\s+)?",
            "",
            lowered,
        ).strip(" .!?")

        if _HOST_LIKE.fullmatch(simplified):
            return {
                "url": f"https://{simplified}",
                "kind": "website",
                "query": "",
            }
        simplified_parsed = urlparse(simplified)
        if simplified_parsed.scheme:
            if (
                simplified_parsed.scheme not in {"http", "https"}
                or not simplified_parsed.netloc
            ):
                raise ValueError("Browser URLs must use http or https")
            return {"url": simplified, "kind": "explicit-url", "query": ""}
        site_name = re.sub(
            r"\s+(?:website|site|home\s*page)$", "", simplified
        ).strip()

        amazon_query = cls._amazon_search_query(site_name)
        if amazon_query:
            return {
                "url": f"https://www.amazon.in/s?k={quote_plus(amazon_query)}",
                "kind": "amazon-india-search",
                "query": amazon_query,
            }

        home_page = _INDIA_HOME_PAGES.get(site_name)
        if home_page:
            return {"url": home_page, "kind": "india-home-page", "query": ""}

        search_query = re.sub(
            r"^(?:(?:search|look\s+up|find)(?:\s+the\s+web)?(?:\s+for)?|show\s+me|display\s+me)\s+",
            "",
            simplified,
        ).strip(" .!?")
        if not search_query:
            raise ValueError("A browser destination or search query is required")
        return {
            "url": (
                "https://www.bing.com/search?"
                f"q={quote_plus(search_query)}&cc=IN&setlang=en-IN"
            ),
            "kind": "india-web-search",
            "query": search_query,
        }

    async def _ensure_page(self) -> Any:
        async with self._state_lock:
            if self._context is not None:
                try:
                    if self._page is None or self._page.is_closed():
                        self._page = await self._context.new_page()
                    return self._page
                except Exception:
                    # A browser can be closed manually while the process remains.
                    # Clear the stale objects and launch a fresh isolated session.
                    self._context = self._page = None
                    if self._playwright is not None:
                        try:
                            await self._playwright.stop()
                        except Exception:
                            pass
                        self._playwright = None

            try:
                from playwright.async_api import async_playwright
            except ImportError as exc:
                raise RuntimeError("Browser support is not installed; run scripts\\setup.ps1") from exc

            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self._playwright = await async_playwright().start()
            errors: list[str] = []
            installed = self._installed_channels()
            for channel in (name for name in ("msedge", "chrome") if name in installed):
                try:
                    self._context = await self._playwright.chromium.launch_persistent_context(
                        str(self.profile_dir),
                        channel=channel,
                        headless=False,
                        viewport=None,
                        no_viewport=True,
                        locale=self.locale,
                        timezone_id=self.timezone_id,
                        args=[
                            "--start-maximized",
                            "--no-first-run",
                            "--no-default-browser-check",
                            "--disable-features=OptimizationGuideModelDownloading",
                            f"--lang={self.locale}",
                        ],
                    )
                    self._engine = channel
                    break
                except Exception as exc:  # Playwright wraps launch errors by platform.
                    errors.append(f"{channel}: {exc}")
            if self._context is None:
                if not installed:
                    errors.append("Microsoft Edge or Google Chrome was not found")
                self._last_error = " | ".join(errors)
                await self._playwright.stop()
                self._playwright = None
                raise RuntimeError(
                    "Ren could not launch its isolated Microsoft Edge or Chrome profile. "
                    + self._last_error
                )
            self._last_error = ""
            pages = [page for page in self._context.pages if not page.is_closed()]
            self._page = pages[-1] if pages else await self._context.new_page()
            return self._page

    async def _active_page(self, fallback: Any) -> Any:
        if self._context is None:
            return fallback
        try:
            pages = [page for page in self._context.pages if not page.is_closed()]
        except Exception:
            return fallback
        if pages:
            self._page = pages[-1]
        return self._page or fallback

    @staticmethod
    async def _settle(page: Any) -> None:
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=5_000)
        except Exception:
            pass
        
        try:
            url = str(getattr(page, "url", ""))
            if "youtube.com" in url:
                await page.wait_for_selector('ytd-player, #movie_player', state='attached', timeout=5000)
                await page.evaluate('''
                    const skip = document.querySelector('.ytp-ad-skip-button, .ytp-ad-skip-button-modern, .ytp-skip-ad-button');
                    if (skip) skip.click();
                ''')
        except Exception:
            pass

        try:
            await page.wait_for_timeout(500)
        except Exception:
            pass

    @staticmethod
    async def _title(page: Any) -> str:
        try:
            return str(await page.title())
        except Exception:
            return ""

    def _invalidate_snapshot(self) -> None:
        # Zero means there are no currently valid references. The generation
        # itself stays monotonic so a reference from an older snapshot can never
        # become valid again after another navigation.
        self._active_snapshot = 0

    @staticmethod
    def _navigation_became_visible(
        previous_url: str, current_url: str, requested_url: str
    ) -> bool:
        if not current_url or current_url == "about:blank":
            return False
        if current_url != previous_url:
            return True
        try:
            return urlparse(current_url).netloc.casefold() == urlparse(
                requested_url
            ).netloc.casefold()
        except ValueError:
            return False

    def _current_ref(self, ref: str) -> str:
        value = _safe_ref(ref)
        match = re.fullmatch(r"s(\d+)-e\d+", value)
        if not match or int(match.group(1)) != self._active_snapshot:
            raise LookupError("Browser target is stale; take a new snapshot")
        return value

    @staticmethod
    def _amazon_search_query(instruction: str) -> str:
        instruction = " ".join(re.sub(r"[,;]+", " ", instruction).split())
        patterns = (
            r"^amazon(?:\s+india|\.in)?(?:\s+(?:and\s+)?then)?(?:\s+and)?\s+search(?:\s+(?:for|up))?\s+(.+)$",
            r"^amazon(?:\s+india|\.in)?\s+(?:and\s+)?inside(?:\s+(?:amazon|it))?\s+search(?:\s+(?:for|up))?\s+(.+)$",
            r"^amazon(?:\s+india|\.in)?\s+(?:and\s+)?search\s+inside(?:\s+(?:amazon|it))?(?:\s+(?:for|up))?\s+(.+)$",
            r"^search\s+amazon(?:\s+india|\.in)?(?:\s+(?:for|up))?\s+(.+)$",
            r"^search(?:\s+(?:for|up))?\s+(.+?)\s+(?:on|in|inside)\s+amazon(?:\s+india|\.in)?$",
        )
        for pattern in patterns:
            match = re.match(pattern, instruction, flags=re.IGNORECASE)
            if match:
                return match.group(1).strip(" .!?")
        return ""

    @staticmethod
    def _installed_channels() -> list[str]:
        def installed_path(environment_name: str, suffix: str) -> str | None:
            root = os.environ.get(environment_name)
            return str(Path(root) / suffix) if root else None

        candidates = {
            "msedge": [
                shutil.which("msedge"),
                installed_path("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
                installed_path("ProgramFiles", "Microsoft/Edge/Application/msedge.exe"),
                installed_path("LOCALAPPDATA", "Microsoft/Edge/Application/msedge.exe"),
            ],
            "chrome": [
                shutil.which("chrome"),
                installed_path("ProgramFiles", "Google/Chrome/Application/chrome.exe"),
                installed_path("ProgramFiles(x86)", "Google/Chrome/Application/chrome.exe"),
                installed_path("LOCALAPPDATA", "Google/Chrome/Application/chrome.exe"),
            ],
        }
        return [
            channel
            for channel, paths in candidates.items()
            if any(path and Path(path).is_file() for path in paths)
        ]


def _safe_ref(ref: str) -> str:
    value = ref.strip()
    if not value or len(value) > 24 or not re.fullmatch(r"s\d+-e\d+", value):
        raise ValueError("Invalid browser target reference")
    return value
