"""Unit tests for Inbound WhatsApp Priority Triage, Spoken Alerts, and Auto-Scheduling."""

import asyncio
import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.core.event_bus import EventBus, Events
from src.core.scheduler import Scheduler
from src.mcp.fast_mcp import FastMCP
from src.mcp.tools.whatsapp_mudslide.inbound_service import WhatsAppInboundService
from src.mcp.tools.whatsapp_mudslide.register import register_whatsapp_mudslide_tools
from src.mcp.tools.whatsapp_mudslide.service import MudslideWhatsAppService
from src.mcp.tools.whatsapp_mudslide.whatsapp_prioritizer import WhatsAppPrioritizer


def test_whatsapp_prioritizer_3tier():
    prioritizer = WhatsAppPrioritizer()

    # 1. Ultra-Urgent: Emergency / Call me
    msg_urgent = {
        "sender_name": "Sid",
        "sender_phone": "+917249588412",
        "text": "Harshit please call me right now, it's urgent!",
    }
    ass_urgent = prioritizer.assess(msg_urgent)
    assert ass_urgent.priority == "ultra_urgent"
    alert = prioritizer.spoken_alert(ass_urgent)
    assert "urgent WhatsApp message from Sid" in alert

    # 2. Event / Schedule: Meeting invitation
    msg_event = {
        "sender_name": "Sid",
        "sender_phone": "+917249588412",
        "text": "Let's connect tomorrow at 4:30 PM for game dev review. Zoom link: https://zoom.us/j/123456",
    }
    ass_event = prioritizer.assess(msg_event)
    assert ass_event.priority == "event_schedule"

    # 3. Normal / Casual: reaction
    msg_casual = {
        "sender_name": "Sid",
        "sender_phone": "+917249588412",
        "text": "haha cool man sounds good 👍",
    }
    ass_casual = prioritizer.assess(msg_casual)
    assert ass_casual.priority == "normal"


def test_whatsapp_inbound_service_triage_flow(tmp_path: Path):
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

        inbox_file = tmp_path / "inbound.jsonl"
        svc = WhatsAppInboundService(event_bus=bus, storage_path=inbox_file)
        svc.scheduler = sched

        # 1. Record 3 messages: 1 Ultra-Urgent, 1 Meeting Event, 1 Casual
        svc.record_incoming_message(
            sender_name="Sid",
            sender_phone="+917249588412",
            text="Call me immediately, emergency with the server build!",
            message_id="msg_001",
        )
        svc.record_incoming_message(
            sender_name="Sid",
            sender_phone="+917249588412",
            text="Meeting on Tuesday, Aug 18 at 5:00 PM to review code.",
            message_id="msg_002",
        )
        svc.record_incoming_message(
            sender_name="Sid",
            sender_phone="+917249588412",
            text="ok cool bro lol",
            message_id="msg_003",
        )

        count = await svc.triage_new_messages(time.time())
        assert count == 3

        # Verify Ultra-Urgent triggered immediate spoken alert & HUD event
        assert any(e[0] == "reminder" and e[1].get("priority") == "ultra_urgent" for e in events)

        # Verify Meeting Event was auto-scheduled in Scheduler!
        active_reminders = sched.list_active()
        assert len(active_reminders) >= 1
        assert any("WhatsApp Event" in r["message"] for r in active_reminders)

        # Verify Inbox Summary payload FastMCP tool
        summary_res = json.loads(svc.inbox_summary_payload({"limit": 5}))
        assert summary_res["status"] == "success"
        assert summary_res["count"] == 3

    asyncio.run(_run())


def test_whatsapp_inbox_fastmcp_registration():
    fast_mcp = FastMCP()
    register_whatsapp_mudslide_tools(fast_mcp.add_tool_instance)

    assert "self.whatsapp.inbox_summary" in fast_mcp.tools
