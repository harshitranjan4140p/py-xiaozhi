"""Unit tests for Scheduler, Autonomous Heartbeat Service, Email Triage, and Scheduler FastMCP Tools."""

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.awareness import MailPrioritizer
from src.awareness.mail_event_extractor import MailEventExtractor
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


def test_mail_event_extractor():
    extractor = MailEventExtractor()

    # 1. Meeting with Zoom link and explicit date
    body = "Let's meet on Tuesday, Aug 18 at 3:30 PM for technical sync.\nZoom link: https://zoom.us/j/987654321"
    event = extractor.extract_event(subject="Tech Architecture Review", body=body, sender="Sid")
    assert event is not None
    assert "Tech Architecture Review" in event.title
    assert event.target_datetime is not None
    assert event.target_datetime.hour == 15
    assert event.target_datetime.minute == 30
    assert "zoom.us/j/987654321" in (event.meeting_link or "")

    # 2. Non-event email
    event_none = extractor.extract_event(subject="Quick hello", body="How are you doing?")
    assert event_none is None


def test_mail_prioritizer_3tier():
    prioritizer = MailPrioritizer()

    # Tier 1: Ultra-Urgent (OTP / Security Alert)
    msg_otp = {
        "from": "Google Security <no-reply@accounts.google.com>",
        "subject": "Your Google verification code is 849201",
        "snippet": "Use verification code 849201 for login verification.",
    }
    ass_otp = prioritizer.assess(msg_otp)
    assert ass_otp.priority == "ultra_urgent"

    # Tier 2: Event / Schedule
    msg_meeting = {
        "from": "Sid <sid@example.com>",
        "subject": "Project sync meeting tomorrow at 3 PM",
        "snippet": "Meeting invitation: let's connect to review game assets.",
    }
    ass_meeting = prioritizer.assess(msg_meeting)
    assert ass_meeting.priority == "event_schedule"

    # Tier 3: Normal / Promotional (stays quiet)
    msg_promo = {
        "from": "Steam Store <store@steampowered.com>",
        "subject": "Weekend Sale: 50% off your wishlist",
        "snippet": "Special promotion deal for this weekend. Unsubscribe here.",
    }
    ass_promo = prioritizer.assess(msg_promo)
    assert ass_promo.priority in ("low", "normal")


def test_heartbeat_gmail_triage_flow(tmp_path: Path):
    async def _run():
        bus = EventBus()
        events = []

        async def _on_reminder(e):
            events.append(("reminder", e))

        async def _on_activity(e):
            events.append(("activity", e))

        bus.on(Events.REMINDER_TRIGGERED, _on_reminder)
        bus.on(Events.SUBAGENT_ACTIVITY, _on_activity)

        sched = Scheduler(storage_path=tmp_path / "reminders.json")
        sched._reminders.clear()

        hb = HeartbeatService(event_bus=bus, interval_seconds=1.0)
        hb.scheduler = sched
        hb.gmail.aliases = ("main",)

        # Mock Gmail messages: 1 Ultra-Urgent, 1 Meeting Event, 1 Newsletter
        mock_messages = [
            {
                "uid": "101",
                "from": "AWS Billing <alerts@amazon.com>",
                "subject": "Payment Failed: Card Declined",
                "snippet": "Your payment failed for server instances. Account suspended if not updated immediately.",
            },
            {
                "uid": "102",
                "from": "Sid <sid@example.com>",
                "subject": "Game Dev Sync",
                "snippet": "Meeting on Tuesday, Aug 18 at 4:00 PM. Meet link: https://meet.google.com/abc-defg-hij",
            },
            {
                "uid": "103",
                "from": "Medium Daily <digest@medium.com>",
                "subject": "Your Daily Newsletter",
                "snippet": "Top stories in technology today. Unsubscribe here.",
            }
        ]

        with patch.object(hb.gmail.store, "get", return_value=("test@gmail.com", "pass123")):
            with patch.object(hb.gmail, "search_payload", return_value=json.dumps({"messages": mock_messages})):
                count = await hb._triage_gmail(time.time())
                assert count == 3

                # Verify Ultra-Urgent triggered alert
                assert any(e[0] == "reminder" and e[1].get("priority") == "ultra_urgent" for e in events)

                # Verify Meeting Event was auto-scheduled in Scheduler!
                active_reminders = sched.list_active()
                assert len(active_reminders) >= 1
                assert any("Game Dev Sync" in r["message"] for r in active_reminders)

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
