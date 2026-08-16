"""Inbound WhatsApp Message Ingestion, 3-Tier Priority Triage, and Autonomous Event Scheduling."""

from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

from src.awareness.mail_event_extractor import MailEventExtractor
from src.core.event_bus import EventBus, Events
from src.core.scheduler import Scheduler
from src.logging import get_logger
from src.memory.memory_manager import MemoryManager
from .contact_matcher import ContactMatcher
from .whatsapp_prioritizer import WhatsAppAssessment, WhatsAppPrioritizer

logger = get_logger()


class WhatsAppInboundService:
    """Service to ingest, prioritize, auto-schedule, and answer queries on WhatsApp incoming messages."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        storage_path: Path | None = None,
    ) -> None:
        self.event_bus = event_bus
        self.storage_path = storage_path or (Path(".runtime") / "whatsapp_inbound.jsonl")
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self.prioritizer = WhatsAppPrioritizer()
        self.event_extractor = MailEventExtractor()
        self.scheduler = Scheduler.get_instance()
        self.mem_manager = MemoryManager.get_instance()
        self.matcher = ContactMatcher()
        self._seen_ids: set[str] = set()
        self._load_seen_ids()

    def _load_seen_ids(self) -> None:
        if self.storage_path.exists():
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.strip():
                            data = json.loads(line)
                            mid = data.get("id")
                            if mid:
                                self._seen_ids.add(str(mid))
            except Exception as e:
                logger.debug("Error loading seen WhatsApp message IDs: %s", e)

    def record_incoming_message(
        self,
        sender_name: str,
        sender_phone: str,
        text: str,
        message_id: str | None = None,
        timestamp: float | None = None,
    ) -> dict[str, Any]:
        """Record an incoming message to the local runtime inbox log."""
        mid = message_id or f"wa_{int(time.time() * 1000)}"
        ts = timestamp or time.time()
        record = {
            "id": mid,
            "sender_name": sender_name,
            "sender_phone": sender_phone,
            "text": text,
            "timestamp": ts,
            "read": False,
        }
        with open(self.storage_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record

    def list_recent_messages(self, limit: int = 10, contact: str | None = None) -> list[dict[str, Any]]:
        """List recently received WhatsApp messages."""
        if not self.storage_path.exists():
            return []
        messages: list[dict[str, Any]] = []
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        messages.append(json.loads(line))
        except Exception as e:
            logger.debug("Error reading WhatsApp messages: %s", e)
            return []

        if contact:
            c_lower = contact.lower()
            messages = [
                m for m in messages
                if c_lower in m.get("sender_name", "").lower() or c_lower in m.get("sender_phone", "").lower()
            ]
        return messages[-limit:]

    async def triage_new_messages(self, now: float | None = None) -> int:
        """Process unread messages: Alert if ultra-urgent, auto-schedule if event, silence if normal."""
        now = now or time.time()
        if not self.storage_path.exists():
            return 0

        unprocessed: list[dict[str, Any]] = []
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        data = json.loads(line)
                        mid = str(data.get("id") or "")
                        if mid and mid not in self._seen_ids:
                            self._seen_ids.add(mid)
                            unprocessed.append(data)
        except Exception as e:
            logger.debug("Error checking WhatsApp inbox: %s", e)
            return 0

        for msg in unprocessed:
            sender = msg.get("sender_name", "Unknown")
            phone = msg.get("sender_phone", "")
            text = msg.get("text", "")
            mid = msg.get("id", "")

            assessment = self.prioritizer.assess(msg)

            # 1. ULTRA-URGENT: Speak aloud immediately + flash HUD card
            if assessment.priority == "ultra_urgent":
                alert_text = self.prioritizer.spoken_alert(assessment)
                logger.warning("🚨 ULTRA-URGENT WHATSAPP: %s", alert_text)
                if self.event_bus:
                    await self.event_bus.emit(Events.REMINDER_TRIGGERED, {
                        "id": f"urgent_wa_{mid}",
                        "message": alert_text,
                        "priority": "ultra_urgent",
                        "sender": sender,
                    })
                    await self.event_bus.emit(Events.SUBAGENT_ACTIVITY, {
                        "status": "WORKING",
                        "task_id": f"wa_{mid}",
                        "task": f"🚨 Urgent WhatsApp from {sender}",
                        "step": assessment.summary[:60],
                        "result": alert_text,
                    })
                self.mem_manager.log_turn(
                    role="assistant",
                    text=f"[Proactive Urgent Alert]: {alert_text}",
                    metadata={"type": "urgent_whatsapp", "sender": sender, "id": mid},
                )

            # 2. EVENT / SCHEDULE: Auto-schedule reminder in Scheduler + Mem0
            elif assessment.priority == "event_schedule":
                event = self.event_extractor.extract_event(subject=f"WhatsApp from {sender}", body=text, sender=sender)
                if event and event.target_timestamp:
                    delay_sec = max(10.0, event.reminder_timestamp - now) if event.reminder_timestamp else 300.0
                    sched_entry = self.scheduler.add_reminder(
                        message=f"WhatsApp Event: {event.title}" + (f" (Link: {event.meeting_link})" if event.meeting_link else ""),
                        time_spec=delay_sec,
                        category="calendar_events",
                        metadata={"whatsapp_id": mid, "sender": sender, "meeting_link": event.meeting_link},
                    )
                    logger.info("📅 Auto-scheduled event from WhatsApp [%s]: %s for %s", mid, event.title, event.raw_date_text)
                    if self.event_bus:
                        await self.event_bus.emit(Events.SUBAGENT_ACTIVITY, {
                            "status": "COMPLETED",
                            "task_id": sched_entry["id"],
                            "task": f"📅 Auto-Scheduled: {event.title}",
                            "step": f"Extracted from {sender}: {event.raw_date_text}",
                            "result": f"Reminder set for {event.raw_date_text}",
                        })
                    self.mem_manager.remember(
                        content=f"Scheduled WhatsApp Event from {sender}: {event.title} at {event.raw_date_text}",
                        category="calendar_events",
                        key=f"wa_event_{mid}",
                    )

            # 3. NORMAL / CASUAL: Quiet digestion into Mem0 inbox memory (100% silent)
            else:
                logger.debug("Silently digested WhatsApp message from %s: %s", sender, text[:40])
                self.mem_manager.remember(
                    content=f"WhatsApp message from {sender} ({phone}): '{text}'",
                    category="whatsapp_inbox",
                    key=f"wa_{mid}",
                    tags=["whatsapp", sender],
                )

        return len(unprocessed)

    # -------------------------------------------------------------------------
    # FastMCP Tool Payloads
    # -------------------------------------------------------------------------
    def inbox_summary_payload(self, args: dict[str, Any] | None = None) -> str:
        """FastMCP tool: summarize latest unread and recent WhatsApp messages."""
        args = args or {}
        limit = int(args.get("limit", 5))
        contact = args.get("contact") or args.get("sender")
        messages = self.list_recent_messages(limit=limit, contact=contact)
        if not messages:
            return json.dumps({
                "status": "success",
                "count": 0,
                "summary": "No recent WhatsApp messages recorded in inbox.",
                "messages": [],
            })

        lines = [f"• {m.get('sender_name', 'Unknown')}: {m.get('text', '')}" for m in messages]
        return json.dumps({
            "status": "success",
            "count": len(messages),
            "summary": f"Found {len(messages)} recent WhatsApp message(s):\n" + "\n".join(lines),
            "messages": messages,
        }, ensure_ascii=False)
