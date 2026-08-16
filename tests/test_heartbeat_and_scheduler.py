"""Unit tests for Scheduler, Autonomous Heartbeat Service, and Scheduler FastMCP Tools."""

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import MagicMock

from src.core.event_bus import EventBus, Events
from src.core.heartbeat_service import HeartbeatService
from src.core.scheduler import Scheduler
from src.mcp.tools.scheduler.register import SchedulerService, register_scheduler_tools
from src.mcp.fast_mcp import FastMCP


def test_scheduler_time_parsing(tmp_path: Path):
    sched = Scheduler(storage_path=tmp_path / "reminders.json")
    assert sched.parse_time_offset("30s") == 30.0
    assert sched.parse_time_offset("10m") == 600.0
    assert sched.parse_time_offset("5 minutes") == 300.0
    assert sched.parse_time_offset("2h") == 7200.0
    assert sched.parse_time_offset(15) == 15.0


def test_scheduler_add_and_trigger(tmp_path: Path):
    sched = Scheduler(storage_path=tmp_path / "reminders.json")

    # Add a reminder 100ms in future
    r = sched.add_reminder("Check game build", 0.05)
    assert r["status"] == "pending"
    assert len(sched.list_active()) == 1

    time.sleep(0.06)
    triggered = sched.check_pending()
    assert len(triggered) == 1
    assert triggered[0]["message"] == "Check game build"
    assert len(sched.list_active()) == 0


def test_scheduler_cancellation(tmp_path: Path):
    sched = Scheduler(storage_path=tmp_path / "reminders.json")
    r = sched.add_reminder("Cancel me", 10.0)
    assert len(sched.list_active()) == 1

    success = sched.cancel(r["id"])
    assert success is True
    assert len(sched.list_active()) == 0


def test_heartbeat_service_tick(tmp_path: Path):
    async def _run():
        bus = EventBus()
        events = []

        async def _on_reminder(e):
            events.append(("reminder", e))

        async def _on_heartbeat(e):
            events.append(("heartbeat", e))

        bus.on(Events.REMINDER_TRIGGERED, _on_reminder)
        bus.on(Events.HEARTBEAT_TICK, _on_heartbeat)

        sched = Scheduler(storage_path=tmp_path / "reminders.json")
        sched._reminders.clear()
        sched.add_reminder("Heartbeat alert", 0.01)

        hb = HeartbeatService(event_bus=bus, interval_seconds=1.0)
        hb.scheduler = sched

        await asyncio.sleep(0.02)
        payload = await hb.tick_once()

        assert payload["tick"] == 1
        assert payload["triggered_reminders_count"] == 1
        assert any(t[0] == "reminder" for t in events)
        assert any(t[0] == "heartbeat" for t in events)

    asyncio.run(_run())


def test_scheduler_fastmcp_tools(tmp_path: Path):
    svc = SchedulerService()
    svc.scheduler = Scheduler(storage_path=tmp_path / "reminders.json")
    svc.scheduler._reminders.clear()

    # 1. Set reminder
    res_set = json.loads(svc.set_reminder_payload({"message": "Send project to Sid", "time": "10m"}))
    assert res_set["status"] == "success"
    r_id = res_set["id"]

    # 2. List reminders
    res_list = json.loads(svc.list_reminders_payload())
    assert res_list["status"] == "success"
    assert res_list["count"] == 1

    # 3. Cancel reminder
    res_cancel = json.loads(svc.cancel_reminder_payload({"reminder_id": r_id}))
    assert res_cancel["status"] == "success"

    # 4. FastMCP registration
    fast_mcp = FastMCP()
    register_scheduler_tools(fast_mcp.add_tool_instance, service=svc)
    assert "self.schedule.set_reminder" in fast_mcp.tools
    assert "self.schedule.list_reminders" in fast_mcp.tools
    assert "self.schedule.cancel_reminder" in fast_mcp.tools
