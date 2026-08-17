"""Autonomous Heartbeat & Self-Awareness Service for Ren AI.

Inspired by ElizaOS service architecture: runs a continuous, lightweight background ticker
that maintains time awareness, sweeps background tasks, and triggers scheduled reminders.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.awareness import MailPrioritizer
from src.awareness.mail_event_extractor import MailEventExtractor
from src.core.event_bus import EventBus, Events
from src.core.scheduler import Scheduler
from src.logging import get_logger
from src.mcp.tools.gmail import GmailService
from src.mcp.tools.whatsapp_mudslide.inbound_service import WhatsAppInboundService
from src.memory.memory_manager import MemoryManager

logger = get_logger()

# Path to persist seen email UIDs across restarts — prevents re-alerting on unread emails
_SEEN_UIDS_PATH = Path(".runtime") / "seen_email_uids.json"


class HeartbeatService:
    """Continuous background ticker for time awareness, scheduler, autonomous Gmail & WhatsApp triage, and worker monitoring."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        *,
        interval_seconds: float = 15.0,
        mail_check_interval_seconds: float = 60.0,
    ) -> None:
        self.event_bus = event_bus
        self.interval = interval_seconds
        self.mail_check_interval = mail_check_interval_seconds
        self.scheduler = Scheduler.get_instance()
        self.mem_manager = MemoryManager.get_instance()
        self.gmail = GmailService()
        self.whatsapp_inbound = WhatsAppInboundService(event_bus=self.event_bus)
        self.prioritizer = MailPrioritizer()
        self.event_extractor = MailEventExtractor()
        self._running = False
        self._task: asyncio.Task | None = None
        self._tick_count = 0
        self._last_mail_check_at = 0.0
        # Fix: load seen UIDs from disk so dedup persists across restarts.
        # Without this, every restart re-processes all unread emails, firing urgent alerts again.
        self._seen_uids: dict[str, set[str]] = self._load_seen_uids()
        # Fix: lock prevents concurrent triage runs when a slow Gmail API takes > 60s
        self._triage_lock: asyncio.Lock = asyncio.Lock()

    # ────────────────────────────── Persistence helpers ──────────────────────────────

    def _load_seen_uids(self) -> dict[str, set[str]]:
        """Load persisted seen email UIDs from disk."""
        try:
            _SEEN_UIDS_PATH.parent.mkdir(parents=True, exist_ok=True)
            if _SEEN_UIDS_PATH.exists():
                raw = json.loads(_SEEN_UIDS_PATH.read_text(encoding="utf-8"))
                return {account: set(uids) for account, uids in raw.items()}
        except Exception as e:
            logger.debug("Could not load seen_email_uids.json: %s", e)
        return {}

    def _save_seen_uids(self) -> None:
        """Persist seen email UIDs to disk."""
        try:
            _SEEN_UIDS_PATH.parent.mkdir(parents=True, exist_ok=True)
            serializable = {account: list(uids) for account, uids in self._seen_uids.items()}
            _SEEN_UIDS_PATH.write_text(
                json.dumps(serializable, ensure_ascii=False), encoding="utf-8"
            )
        except Exception as e:
            logger.debug("Could not save seen_email_uids.json: %s", e)

    # ─────────────────────────────── Lifecycle ───────────────────────────────────────

    async def start(self) -> None:
        """Start the autonomous heartbeat service."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="ren_heartbeat_loop")
        logger.info("Autonomous Heartbeat Service started (interval=%.1fs, mail_interval=%.1fs)", self.interval, self.mail_check_interval)

    async def stop(self) -> None:
        """Stop the heartbeat service."""
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        logger.info("Autonomous Heartbeat Service stopped")

    async def _run_loop(self) -> None:
        while self._running:
            try:
                await self.tick_once()
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("Error in HeartbeatService tick: %s", e, exc_info=True)

            try:
                await asyncio.sleep(self.interval)
            except asyncio.CancelledError:
                break

    async def tick_once(self) -> dict[str, Any]:
        """Execute a single heartbeat tick."""
        self._tick_count += 1
        now = time.time()
        now_dt = datetime.fromtimestamp(now, timezone.utc)
        now_iso = now_dt.isoformat()

        # 1. Check & Trigger Due Reminders
        triggered_reminders = self.scheduler.check_pending(now)
        for r in triggered_reminders:
            msg = r.get("message", "Scheduled Reminder")
            logger.info("⏰ Heartbeat triggered reminder [%s]: %s", r.get("id"), msg)

            if self.event_bus:
                # Broadcast reminder triggered event
                await self.event_bus.emit(Events.REMINDER_TRIGGERED, r)
                # Display on GUI HUD card
                await self.event_bus.emit(Events.SUBAGENT_ACTIVITY, {
                    "status": "COMPLETED",
                    "task_id": r.get("id"),
                    "task": f"⏰ Reminder: {msg}",
                    "step": "Alert triggered on schedule",
                    "result": f"Reminder due: {msg}",
                })

            # Record in conversation memory so Ren's cognitive engine remembers it
            try:
                self.mem_manager.log_turn(
                    role="assistant",
                    text=f"[Scheduled Alarm Triggered]: {msg}",
                    metadata={"reminder_id": r.get("id"), "type": "reminder"},
                )
            except Exception as mem_err:
                logger.debug("Failed logging reminder to memory: %s", mem_err)

        # 2. Autonomous Background Gmail & WhatsApp Triage
        # Fix: _triage_lock ensures only one triage run at a time — if Gmail API is slow
        # and takes >60s, the next tick skips rather than running a concurrent triage
        # that could schedule duplicate reminders for the same email.
        mail_triage_count = 0
        if (now - self._last_mail_check_at) >= self.mail_check_interval:
            if self._triage_lock.locked():
                logger.debug("HeartbeatService: Gmail triage still running, skipping this tick")
            else:
                self._last_mail_check_at = now
                async with self._triage_lock:
                    mail_triage_count = await self._triage_gmail(now)

        wa_triage_count = 0
        try:
            wa_triage_count = await self.whatsapp_inbound.triage_new_messages(now)
        except Exception as wa_err:
            logger.debug("WhatsApp triage error notice: %s", wa_err)

        # 3. Check Active Background Tasks
        active_tasks_count = 0
        try:
            from src.mcp.deep_agent_worker import DeepAgentWorker
            worker = DeepAgentWorker.get_instance()
            active_tasks_count = sum(1 for t in worker.list_tasks(20) if t.get("status") == "in_progress")
        except Exception:
            pass

        active_reminders = len(self.scheduler.list_active())

        # 4. Publish Heartbeat Pulse
        heartbeat_payload = {
            "tick": self._tick_count,
            "timestamp": now,
            "time_iso": now_iso,
            "active_tasks_count": active_tasks_count,
            "pending_reminders_count": active_reminders,
            "triggered_reminders_count": len(triggered_reminders),
            "mail_triage_count": mail_triage_count,
            "whatsapp_triage_count": wa_triage_count,
        }

        if self.event_bus:
            await self.event_bus.emit(Events.HEARTBEAT_TICK, heartbeat_payload)

        return heartbeat_payload

    async def _triage_gmail(self, now: float) -> int:
        """Fetch and triage unread emails: Alert if ultra-urgent, auto-schedule if event, silence if normal."""
        processed_count = 0
        try:
            loop = asyncio.get_running_loop()
            for alias in self.gmail.aliases:
                credential = self.gmail.store.get(alias)
                if not credential:
                    continue

                if alias not in self._seen_uids:
                    self._seen_uids[alias] = set()

                # Search unread messages
                search_res = await loop.run_in_executor(
                    None,
                    lambda a=alias: json.loads(self.gmail.search_payload({"account": a, "unread_only": True, "limit": 10}))
                )
                messages = search_res.get("messages", [])

                for msg in messages:
                    uid = str(msg.get("uid") or msg.get("id") or "")
                    if uid in self._seen_uids[alias]:
                        continue
                    self._seen_uids[alias].add(uid)
                    # Persist immediately so dedup survives restarts
                    self._save_seen_uids()
                    processed_count += 1

                    assessment = self.prioritizer.assess(msg)
                    subject = msg.get("subject", "(no subject)")
                    body = msg.get("snippet") or msg.get("body") or ""
                    sender = assessment.sender_name

                    # A. ULTRA-URGENT: Proactively speak & flash HUD
                    if assessment.priority == "ultra_urgent":
                        alert_text = self.prioritizer.spoken_alert(alias, assessment)
                        logger.warning("🚨 ULTRA-URGENT EMAIL: %s", alert_text)
                        if self.event_bus:
                            await self.event_bus.emit(Events.REMINDER_TRIGGERED, {
                                "id": f"urgent_mail_{uid}",
                                "message": alert_text,
                                "priority": "ultra_urgent",
                            })
                            await self.event_bus.emit(Events.SUBAGENT_ACTIVITY, {
                                "status": "WORKING",
                                "task_id": f"urgent_{uid}",
                                "task": f"🚨 Urgent Mail: {subject}",
                                "step": f"From {sender}: {assessment.summary[:60]}",
                                "result": alert_text,
                            })
                        self.mem_manager.log_turn(
                            role="assistant",
                            text=f"[Proactive Urgent Alert]: {alert_text}",
                            metadata={"type": "urgent_email", "uid": uid, "sender": sender},
                        )

                    # B. EVENT / SCHEDULE: Auto-extract date & schedule reminder in Scheduler
                    elif assessment.priority == "event_schedule":
                        event = self.event_extractor.extract_event(subject, body, sender)
                        if event and event.target_timestamp:
                            delay_sec = max(10.0, event.reminder_timestamp - now) if event.reminder_timestamp else 300.0
                            sched_entry = self.scheduler.add_reminder(
                                message=f"Meeting / Deadline: {event.title}" + (f" (Link: {event.meeting_link})" if event.meeting_link else ""),
                                time_spec=delay_sec,
                                category="calendar_events",
                                metadata={"email_uid": uid, "meeting_link": event.meeting_link, "event_time": event.target_datetime.isoformat() if event.target_datetime else None},
                            )
                            logger.info("📅 Auto-scheduled event from email [%s]: %s for %s", uid, event.title, event.raw_date_text)
                            if self.event_bus:
                                await self.event_bus.emit(Events.SUBAGENT_ACTIVITY, {
                                    "status": "COMPLETED",
                                    "task_id": sched_entry["id"],
                                    "task": f"📅 Auto-Scheduled: {event.title}",
                                    "step": f"Extracted date: {event.raw_date_text}",
                                    "result": f"Reminder set for {event.raw_date_text}",
                                })
                            self.mem_manager.remember(
                                content=f"Scheduled Event from email: {event.title} at {event.raw_date_text}. Meeting link: {event.meeting_link or 'None'}",
                                category="calendar_events",
                                key=f"event_{uid}",
                            )

                    # C. NORMAL: Silent digestion into Mem0 inbox memory (completely quiet)
                    else:
                        logger.debug("Silently digested normal email from %s: %s", sender, subject)
                        self.mem_manager.remember(
                            content=f"Email from {sender}: Subject: '{subject}'. Summary: {assessment.summary}",
                            category="email_inbox",
                            key=f"mail_{uid}",
                            tags=["email", alias],
                        )

        except Exception as e:
            logger.debug("Gmail autonomous triage check notice: %s", e)

        return processed_count
