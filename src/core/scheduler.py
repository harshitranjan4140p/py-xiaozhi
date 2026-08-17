"""Persistent Reminder & Action Scheduler for Ren AI.

Provides thread-safe scheduling, natural time parsing, and persistence across PC restarts.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from src.logging import get_logger

logger = get_logger()


class Scheduler:
    """Thread-safe persistent task and reminder scheduler."""

    _instance: Scheduler | None = None
    _lock = threading.RLock()

    def __init__(self, storage_path: Path | str | None = None) -> None:
        if storage_path:
            self._storage_path = Path(storage_path)
        else:
            runtime_dir = Path.cwd() / ".runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            self._storage_path = runtime_dir / "reminders.json"

        self._reminders: list[dict[str, Any]] = []
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._load()

    @classmethod
    def get_instance(cls) -> Scheduler:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _load(self) -> None:
        with self._lock:
            if self._storage_path.exists():
                try:
                    data = json.loads(self._storage_path.read_text(encoding="utf-8"))
                    if isinstance(data, list):
                        self._reminders = data
                        self._prune_stale_records()
                except Exception as e:
                    logger.warning("Failed to load reminders file: %s", e)
                    self._reminders = []
            else:
                self._reminders = []

    def _prune_stale_records(self, max_history_days: int = 7) -> None:
        """Prune historical triggered/cancelled reminders older than max_history_days (default 7 days)."""
        cutoff = time.time() - (max_history_days * 86400)
        before = len(self._reminders)
        self._reminders = [
            r for r in self._reminders
            if r.get("status") == "pending" or r.get("trigger_at", r.get("created_at", 0)) > cutoff
        ]
        if len(self._reminders) < before:
            logger.debug("Scheduler: pruned %d expired reminder records", before - len(self._reminders))

    def _save(self) -> None:
        with self._lock:
            try:
                self._storage_path.parent.mkdir(parents=True, exist_ok=True)
                temp = self._storage_path.with_suffix(".tmp")
                temp.write_text(
                    json.dumps(self._reminders, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                temp.replace(self._storage_path)
            except Exception as e:
                logger.error("Failed to save reminders: %s", e)

    def parse_time_offset(self, time_spec: str | int | float) -> float:
        """Parse natural language time spec (e.g. '10m', '5 minutes', '2 hours', '30s') into seconds."""
        if isinstance(time_spec, (int, float)):
            return float(time_spec)

        spec = str(time_spec).strip().lower()
        if spec.isdigit():
            return float(spec)

        # Seconds: '30s', '30 sec', '30 seconds'
        m_s = re.search(r"(\d+(?:\.\d+)?)\s*(?:s|sec|secs|seconds?)", spec)
        if m_s:
            return float(m_s.group(1))

        # Minutes: '10m', '10 min', '10 mins', '10 minutes'
        m_m = re.search(r"(\d+(?:\.\d+)?)\s*(?:m|min|mins|minutes?)", spec)
        if m_m:
            return float(m_m.group(1)) * 60.0

        # Hours: '2h', '2 hrs', '2 hours'
        m_h = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hours?)", spec)
        if m_h:
            return float(m_h.group(1)) * 3600.0

        # Default fallback to 60 seconds if unknown format
        return 60.0

    def add_reminder(
        self,
        message: str,
        time_spec: str | int | float,
        *,
        category: str = "general",
        metadata: dict[str, Any] | None = None,
        persistent_loop: bool = False,
        interval_sec: int = 20,
        max_repeats: int = 15,
        condition_to_stop: str | None = None,
    ) -> dict[str, Any]:
        """Schedule a new reminder, with optional persistent follow-up looping."""
        delay_sec = self.parse_time_offset(time_spec)
        now = time.time()
        trigger_at = now + delay_sec
        due_iso = datetime.fromtimestamp(trigger_at, timezone.utc).isoformat()

        reminder_id = f"rem_{uuid.uuid4().hex[:8]}"
        entry = {
            "id": reminder_id,
            "message": message.strip(),
            "category": category,
            "created_at": now,
            "trigger_at": trigger_at,
            "due_iso": due_iso,
            "status": "pending",
            "metadata": metadata or {},
            "persistent_loop": persistent_loop,
            "interval_sec": interval_sec,
            "max_repeats": max_repeats,
            "repeat_count": 0,
            "condition_to_stop": condition_to_stop or message.strip(),
        }

        with self._lock:
            self._reminders.append(entry)
            self._save()

        logger.info(
            "Scheduled reminder [%s] '%s' in %.1fs (persistent=%s, interval=%ss)",
            reminder_id, message, delay_sec, persistent_loop, interval_sec,
        )
        return entry

    def check_pending(self, now: float | None = None) -> list[dict[str, Any]]:
        """Check and return all reminders that are due for execution."""
        current = now or time.time()
        triggered = []

        with self._lock:
            for r in self._reminders:
                if r.get("status") == "pending" and r.get("trigger_at", 0) <= current:
                    is_loop = r.get("persistent_loop", False)
                    repeat_cnt = r.get("repeat_count", 0)
                    max_reps = r.get("max_repeats", 15)

                    if is_loop and repeat_cnt < max_reps:
                        # Schedule next follow-up occurrence
                        r["repeat_count"] = repeat_cnt + 1
                        r["trigger_at"] = current + r.get("interval_sec", 20)
                        r["last_fired_at"] = current
                        triggered.append(dict(r))  # emit copy for firing
                        logger.info(
                            "Persistent reminder [%s] fired #%d. Next follow-up in %ds",
                            r.get("id"), r["repeat_count"], r.get("interval_sec", 20),
                        )
                    else:
                        r["status"] = "triggered"
                        r["triggered_at"] = current
                        triggered.append(r)

            if triggered:
                self._save()

        for r in triggered:
            for listener in list(self._listeners):
                try:
                    listener(r)
                except Exception as e:
                    logger.error("Reminder listener error: %s", e)

        return triggered

    def resolve_persistent_reminder(self, condition_or_id: str) -> bool:
        """Terminate a persistent reminder loop when the user confirms completion (e.g. 'drank water')."""
        needle = condition_or_id.lower().strip()
        with self._lock:
            for r in self._reminders:
                if r.get("status") == "pending" and r.get("persistent_loop"):
                    r_id = r.get("id", "").lower()
                    r_cond = str(r.get("condition_to_stop", "")).lower()
                    r_msg = str(r.get("message", "")).lower()

                    if needle in r_id or needle in r_cond or needle in r_msg or r_cond in needle:
                        r["status"] = "completed"
                        r["resolved_at"] = time.time()
                        self._save()
                        logger.info("✅ Resolved persistent reminder [%s] on condition '%s'", r.get("id"), condition_or_id)
                        return True
        return False

    def list_active(self) -> list[dict[str, Any]]:
        """List all upcoming active reminders."""
        with self._lock:
            return [r for r in self._reminders if r.get("status") == "pending"]

    def cancel(self, reminder_id: str) -> bool:
        """Cancel an active reminder."""
        with self._lock:
            for r in self._reminders:
                if r.get("id") == reminder_id and r.get("status") == "pending":
                    r["status"] = "cancelled"
                    self._save()
                    logger.info("Cancelled reminder [%s]", reminder_id)
                    return True
        return False

    def add_listener(self, listener: Callable[[dict[str, Any]], None]) -> None:
        """Register a callback for when a reminder triggers."""
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)
