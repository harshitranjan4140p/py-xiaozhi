import asyncio
import json
from datetime import datetime

import pytest

from src.mcp.tools.time_tools.service import TimerService
from src.mcp.tools.web_access.service import (
    _ReadableTextParser,
    _require_public_url,
)


def test_current_datetime_is_timezone_aware():
    payload = json.loads(TimerService.current_datetime())

    assert payload["weekday"]
    assert payload["timezone_name"]
    assert datetime.fromisoformat(payload["local_iso"]).tzinfo is not None


def test_timer_can_start_list_and_cancel():
    service = TimerService()
    started = json.loads(service.start_timer({"seconds": 60, "label": "Tea"}))

    listed = json.loads(service.list_timers())
    assert listed["active_count"] == 1
    assert listed["timers"][0]["label"] == "Tea"

    cancelled = json.loads(
        service.cancel_timer({"timer_id_or_label": started["timer_id"]})
    )
    assert cancelled["status"] == "cancelled"
    assert json.loads(service.list_timers())["active_count"] == 0


def test_page_parser_removes_script_content():
    parser = _ReadableTextParser()
    parser.feed(
        "<html><title>Example</title><script>steal()</script>"
        "<article><h1>Hello</h1><p>Useful text.</p></article></html>"
    )

    title, text = parser.result()
    assert title == "Example"
    assert "Useful text" in text
    assert "steal" not in text


@pytest.mark.asyncio
async def test_page_reader_blocks_private_addresses():
    for url in (
        "http://localhost/private",
        "http://127.0.0.1/private",
        "http://169.254.169.254/latest/meta-data",
    ):
        with pytest.raises(ValueError, match="private|Local"):
            await asyncio.wait_for(_require_public_url(url), timeout=2)
