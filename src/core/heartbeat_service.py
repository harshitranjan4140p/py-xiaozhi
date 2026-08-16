"""Autonomous Heartbeat & Self-Awareness Service for Ren AI.

Inspired by ElizaOS service architecture: runs a continuous, lightweight background ticker
that maintains time awareness, sweeps background tasks, and triggers scheduled reminders.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any

from src.core.event_bus import EventBus, Events
from src.core.scheduler import Scheduler
from src.logging import get_logger
from src.memory.memory_manager import MemoryManager

logger = get_logger()


class HeartbeatService:
    """Continuous background ticker for time awareness, scheduler, and background worker monitoring."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        *,
        interval_seconds: float = 15.0,
    ) -> None:
        self.event_bus = event_bus
        self.interval = interval_seconds
        self.scheduler = Scheduler.get_instance()
        self.mem_manager = MemoryManager.get_instance()
        self._running = False
        self._task: asyncio.Task | None = None
        self._tick_count = 0

    async def start(self) -> None:
        """Start the autonomous heartbeat service."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="ren_heartbeat_loop")
        logger.info("Autonomous Heartbeat Service started (interval=%.1fs)", self.interval)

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

        # 2. Check Active Background Tasks
        active_tasks_count = 0
        try:
            from src.mcp.deep_agent_worker import DeepAgentWorker
            worker = DeepAgentWorker.get_instance()
            active_tasks_count = sum(1 for t in worker.list_tasks(20) if t.get("status") == "in_progress")
        except Exception:
            pass

        active_reminders = len(self.scheduler.list_active())

        # 3. Publish Heartbeat Pulse
        heartbeat_payload = {
            "tick": self._tick_count,
            "timestamp": now,
            "time_iso": now_iso,
            "active_tasks_count": active_tasks_count,
            "pending_reminders_count": active_reminders,
            "triggered_reminders_count": len(triggered_reminders),
        }

        if self.event_bus:
            await self.event_bus.emit(Events.HEARTBEAT_TICK, heartbeat_payload)

        return heartbeat_payload
