from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import pytest


def test_google_calendar_url_validation():
    from src.mcp.tools.calendar.service import validate_google_ical_url

    valid = "https://calendar.google.com/calendar/ical/test%40gmail.com/private-secret/basic.ics"
    assert validate_google_ical_url(valid) == valid
    with pytest.raises(ValueError):
        validate_google_ical_url("https://example.com/private-secret/basic.ics")


def test_calendar_accounts_do_not_reveal_urls():
    from src.mcp.tools.calendar.service import CalendarService

    class Store:
        aliases = ("main", "school")

        def get(self, alias):
            return "https://calendar.google.com/secret" if alias == "main" else None

    payload = json.loads(CalendarService(Store()).accounts_payload({}))
    assert payload["accounts"][0]["configured"] is True
    assert "calendar.google.com" not in json.dumps(payload)


def test_calendar_upcoming_is_bounded_and_sorted(monkeypatch):
    from src.mcp.tools.calendar.service import CalendarService

    class Store:
        aliases = ("main", "school")

        def get(self, alias):
            return "configured" if alias == "main" else None

    service = CalendarService(Store())

    async def events(_aliases, start, _end):
        return [
            {"title": "later", "start": (start + timedelta(hours=2)).isoformat()},
            {"title": "soon", "start": (start + timedelta(hours=1)).isoformat()},
        ]

    monkeypatch.setattr(service, "_events", events)
    payload = json.loads(
        asyncio.run(service.upcoming_payload({"account": "main", "days": 999, "limit": 1}))
    )
    assert payload["days"] == 31
    assert len(payload["events"]) == 1
    assert payload["truncated"] is True
