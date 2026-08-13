"""Read-only Google Calendar access through private iCal feeds."""

from __future__ import annotations

import asyncio
import json
import os
from datetime import date, datetime, time, timedelta
from typing import Any
from urllib.parse import urlsplit

import aiohttp
import recurring_ical_events
from icalendar import Calendar

_TARGET_PREFIX = "RenAI.Calendar."


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def validate_google_ical_url(url: str) -> str:
    value = url.strip()
    parsed = urlsplit(value)
    if parsed.scheme.casefold() != "https":
        raise ValueError("Calendar feed must use encrypted https://")
    if (parsed.hostname or "").casefold() != "calendar.google.com":
        raise ValueError("Only a Google Calendar iCal feed is accepted")
    if not parsed.path.casefold().endswith("/basic.ics") or "/private-" not in parsed.path:
        raise ValueError("Use Google Calendar's Secret address in iCal format")
    if parsed.username or parsed.password or parsed.fragment:
        raise ValueError("Calendar feed contains unsupported URL components")
    return value


class WindowsCalendarCredentialStore:
    """Store secret calendar feed URLs in Windows Credential Manager."""

    aliases = ("main", "school")

    @staticmethod
    def target(alias: str) -> str:
        normalized = alias.strip().casefold()
        if normalized not in WindowsCalendarCredentialStore.aliases:
            raise ValueError("Calendar alias must be main or school")
        return _TARGET_PREFIX + normalized

    def set(self, alias: str, url: str) -> None:
        if os.name != "nt":
            raise RuntimeError("Secure calendar storage currently requires Windows")
        import win32cred

        value = validate_google_ical_url(url)
        credential = {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": self.target(alias),
            "UserName": alias.casefold(),
            "CredentialBlob": value,
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            "Comment": "Read-only Google Calendar feed for Ren AI",
        }
        win32cred.CredWrite(credential, 0)

    def get(self, alias: str) -> str | None:
        if os.name != "nt":
            return None
        import pywintypes
        import win32cred

        try:
            credential = win32cred.CredRead(
                self.target(alias), win32cred.CRED_TYPE_GENERIC
            )
        except pywintypes.error:
            return None
        blob = credential.get("CredentialBlob", b"")
        value = blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)
        try:
            return validate_google_ical_url(value)
        except ValueError:
            return None

    def delete(self, alias: str) -> bool:
        if os.name != "nt":
            return False
        import pywintypes
        import win32cred

        try:
            win32cred.CredDelete(self.target(alias), win32cred.CRED_TYPE_GENERIC)
            return True
        except pywintypes.error:
            return False


class CalendarService:
    """Fetch and query bounded, read-only calendar events."""

    def __init__(self, store: WindowsCalendarCredentialStore | None = None) -> None:
        self.store = store or WindowsCalendarCredentialStore()

    def accounts_payload(self, _args: dict[str, Any]) -> str:
        return _json(
            {
                "mode": "read-only",
                "accounts": [
                    {"alias": alias, "configured": self.store.get(alias) is not None}
                    for alias in self.store.aliases
                ],
            }
        )

    async def upcoming_payload(self, args: dict[str, Any]) -> str:
        days = max(1, min(int(args.get("days", 7)), 31))
        limit = max(1, min(int(args.get("limit", 20)), 50))
        aliases = self._selected_aliases(args.get("account"))
        now = datetime.now().astimezone()
        events = await self._events(aliases, now, now + timedelta(days=days))
        return _json(
            {
                "from": now.isoformat(),
                "days": days,
                "events": events[:limit],
                "truncated": len(events) > limit,
            }
        )

    async def search_payload(self, args: dict[str, Any]) -> str:
        query = str(args.get("query") or "").strip().casefold()
        if not query:
            raise ValueError("A calendar search query is required")
        days = max(1, min(int(args.get("days", 90)), 366))
        limit = max(1, min(int(args.get("limit", 20)), 50))
        aliases = self._selected_aliases(args.get("account"))
        now = datetime.now().astimezone()
        events = await self._events(aliases, now, now + timedelta(days=days))
        matches = [
            event
            for event in events
            if query
            in " ".join(
                str(event.get(field) or "").casefold()
                for field in ("title", "location", "description")
            )
        ]
        return _json(
            {
                "query": query,
                "days": days,
                "events": matches[:limit],
                "truncated": len(matches) > limit,
            }
        )

    def _selected_aliases(self, requested: Any) -> list[str]:
        value = str(requested or "all").strip().casefold()
        aliases = list(self.store.aliases) if value in {"", "all"} else [value]
        if any(alias not in self.store.aliases for alias in aliases):
            raise ValueError("Calendar account must be main, school, or all")
        configured = [alias for alias in aliases if self.store.get(alias)]
        if not configured:
            raise RuntimeError("No requested calendar account is configured")
        return configured

    async def _events(
        self, aliases: list[str], start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        groups = await asyncio.gather(
            *(self._fetch_alias(alias, start, end) for alias in aliases)
        )
        events = [event for group in groups for event in group]
        return sorted(events, key=lambda item: item["start"])

    async def _fetch_alias(
        self, alias: str, start: datetime, end: datetime
    ) -> list[dict[str, Any]]:
        url = self.store.get(alias)
        if not url:
            return []
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            # A private iCal URL is itself a bearer secret. Do not follow a
            # redirect to another host or accept calendar data from one.
            async with session.get(url, allow_redirects=False) as response:
                response.raise_for_status()
                data = await response.read()
                if len(data) > 10 * 1024 * 1024:
                    raise ValueError("Calendar feed is unexpectedly large")
        calendar = Calendar.from_ical(data)
        components = recurring_ical_events.of(calendar).between(start, end)
        return [self._event_payload(alias, event, start.tzinfo) for event in components]

    @staticmethod
    def _as_datetime(value: date | datetime, timezone) -> tuple[datetime, bool]:
        if isinstance(value, datetime):
            result = value.replace(tzinfo=timezone) if value.tzinfo is None else value
            return result.astimezone(timezone), False
        return datetime.combine(value, time.min, tzinfo=timezone), True

    def _event_payload(self, alias: str, event: Any, timezone) -> dict[str, Any]:
        start, all_day = self._as_datetime(event.decoded("DTSTART"), timezone)
        raw_end = event.decoded("DTEND", default=None)
        end = self._as_datetime(raw_end, timezone)[0] if raw_end else start
        description = str(event.get("DESCRIPTION") or "").strip()
        return {
            "account": alias,
            "title": str(event.get("SUMMARY") or "Untitled event").strip(),
            "start": start.isoformat(),
            "end": end.isoformat(),
            "all_day": all_day,
            "location": str(event.get("LOCATION") or "").strip()[:300],
            "description": description[:1000],
        }
