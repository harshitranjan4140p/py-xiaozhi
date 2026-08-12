"""Local date/time awareness and persistent-in-process countdown timers."""

from __future__ import annotations

import ctypes
import json
import sys
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from src.logging import get_logger

logger = get_logger()


@dataclass
class _TimerRecord:
    timer_id: str
    label: str
    created_at: datetime
    due_at: datetime
    timer: threading.Timer


class TimerService:
    """Own countdown timers and notify the user locally when they expire."""

    def __init__(self) -> None:
        self._timers: dict[str, _TimerRecord] = {}
        self._lock = threading.RLock()

    @staticmethod
    def current_datetime(_args: dict[str, Any] | None = None) -> str:
        now = datetime.now().astimezone()
        utc_now = now.astimezone(timezone.utc)
        result = {
            "local_iso": now.isoformat(timespec="seconds"),
            "local_human": now.strftime("%A, %d %B %Y at %I:%M:%S %p"),
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S"),
            "weekday": now.strftime("%A"),
            "timezone_name": now.tzname(),
            "utc_offset": now.strftime("%z"),
            "utc_iso": utc_now.isoformat(timespec="seconds"),
            "unix_timestamp": int(now.timestamp()),
        }
        return json.dumps(result, ensure_ascii=False)

    def start_timer(self, args: dict[str, Any]) -> str:
        seconds = int(args["seconds"])
        label = (args.get("label") or "Timer finished").strip()[:160]
        now = datetime.now().astimezone()
        due_at = now + timedelta(seconds=seconds)
        timer_id = uuid.uuid4().hex[:8]

        timer = threading.Timer(seconds, self._timer_expired, args=(timer_id,))
        timer.daemon = True
        record = _TimerRecord(timer_id, label, now, due_at, timer)
        with self._lock:
            self._timers[timer_id] = record
        timer.start()

        logger.info("Timer started: id=%s seconds=%s label=%s", timer_id, seconds, label)
        return json.dumps(
            {
                "status": "started",
                "timer_id": timer_id,
                "label": label,
                "duration_seconds": seconds,
                "due_at": due_at.isoformat(timespec="seconds"),
                "notification": "A local sound and popup will appear on this PC.",
            },
            ensure_ascii=False,
        )

    def list_timers(self, _args: dict[str, Any] | None = None) -> str:
        now = datetime.now().astimezone()
        with self._lock:
            records = sorted(self._timers.values(), key=lambda item: item.due_at)
        timers = [
            {
                "timer_id": item.timer_id,
                "label": item.label,
                "due_at": item.due_at.isoformat(timespec="seconds"),
                "remaining_seconds": max(0, int((item.due_at - now).total_seconds())),
            }
            for item in records
        ]
        return json.dumps({"active_count": len(timers), "timers": timers})

    def cancel_timer(self, args: dict[str, Any]) -> str:
        requested = (args.get("timer_id_or_label") or "").strip()
        with self._lock:
            timer_id = self._find_timer_id(requested)
            record = self._timers.pop(timer_id, None) if timer_id else None
        if record is None:
            return json.dumps(
                {"status": "not_found", "requested": requested},
                ensure_ascii=False,
            )
        record.timer.cancel()
        logger.info("Timer cancelled: id=%s label=%s", record.timer_id, record.label)
        return json.dumps(
            {
                "status": "cancelled",
                "timer_id": record.timer_id,
                "label": record.label,
            },
            ensure_ascii=False,
        )

    def shutdown(self) -> None:
        with self._lock:
            records = list(self._timers.values())
            self._timers.clear()
        for record in records:
            record.timer.cancel()

    def _find_timer_id(self, requested: str) -> str | None:
        if requested in self._timers:
            return requested
        folded = requested.casefold()
        for timer_id, record in self._timers.items():
            if record.label.casefold() == folded:
                return timer_id
        if not requested and self._timers:
            return max(self._timers.values(), key=lambda item: item.created_at).timer_id
        return None

    def _timer_expired(self, timer_id: str) -> None:
        with self._lock:
            record = self._timers.pop(timer_id, None)
        if record is None:
            return
        logger.info("Timer expired: id=%s label=%s", record.timer_id, record.label)
        self._notify(record.label)

    @staticmethod
    def _notify(label: str) -> None:
        if sys.platform == "win32":
            try:
                import winsound

                for frequency in (880, 988, 1047):
                    winsound.Beep(frequency, 250)
                try:
                    import pythoncom
                    import win32com.client

                    pythoncom.CoInitialize()
                    try:
                        speaker = win32com.client.Dispatch("SAPI.SpVoice")
                        speaker.Speak(f"Timer complete. {label}")
                    finally:
                        pythoncom.CoUninitialize()
                except Exception as exc:
                    logger.debug("Windows timer voice announcement failed: %s", exc)
                flags = 0x00000040 | 0x00040000  # information + topmost
                ctypes.windll.user32.MessageBoxW(0, label, "Ren AI Timer", flags)
                return
            except Exception as exc:
                logger.warning("Windows timer notification failed: %s", exc)
        print(f"\aRen AI timer: {label}", flush=True)
