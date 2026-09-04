from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from .events import EventHub
from .models import SignalCreate, SignalSeverity


class AmbientObserver:
    """RAM-only desktop awareness with privacy-preserving situation detection."""

    _SENSITIVE = {
        "1password", "bitwarden", "keepass", "bank", "payment", "incognito",
        "inprivate", "password", "otp", "whatsapp", "signal", "telegram",
    }
    _INTERRUPTING = {"zoom", "teams", "webex", "obs64", "powerpnt", "vlc", "spotify"}

    def __init__(
        self,
        events: EventHub,
        proactive: Any | None = None,
        *,
        sensitive_processes: tuple[str, ...] | None = None,
        interrupting_processes: tuple[str, ...] | None = None,
    ) -> None:
        self.events = events
        self.proactive = proactive
        self.sensitive_processes = {
            value.casefold() for value in (sensitive_processes or self._SENSITIVE)
        }
        self.interrupting_processes = {
            value.casefold() for value in (interrupting_processes or self._INTERRUPTING)
        }
        self._running = False
        self._worker: asyncio.Task[None] | None = None
        self._last_candidate = ""

    async def start(self) -> None:
        self._running = True
        if self.proactive is not None and (self._worker is None or self._worker.done()):
            self._worker = asyncio.create_task(
                self._observe_loop(), name="ren-ambient-situations"
            )

    async def stop(self) -> None:
        self._running = False
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None

    def latest_scene(self) -> dict[str, Any] | None:
        if not self._running:
            return None
        activity = self.events.desktop_activity(limit=12)
        if activity["latest"] is None:
            return None
        return {
            "source": "local-semantic-desktop-activity",
            "volatile": True,
            "persisted": False,
            "captures_images": False,
            "summary": activity["summary"],
        }

    async def observe_once(self) -> dict[str, Any] | None:
        activity = self.events.desktop_activity(limit=12)
        summary = activity.get("summary") or {}
        latest = activity.get("latest") or {}
        if not summary.get("aware"):
            return None
        process = str(latest.get("process") or "").casefold()
        window = str(latest.get("window") or "").casefold()
        combined = f"{process} {window}"
        if any(term in combined for term in self.sensitive_processes):
            return None
        duration = float(summary.get("active_for_seconds") or 0)
        kind = title = generic_summary = ""
        severity = SignalSeverity.INFO
        usefulness = 0.0
        if duration >= 45 and any(
            term in combined for term in ("error", "failed", "exception", "crash")
        ):
            kind = "repeated-error-context"
            title = "A work error may need attention"
            generic_summary = "The same non-sensitive error context has remained active for at least 45 seconds."
            severity = SignalSeverity.HIGH
            usefulness = 0.90
        elif duration >= 900 and "download" in combined:
            kind = "stalled-download-context"
            title = "A download may be stalled"
            generic_summary = "A non-sensitive download context has remained active for at least 15 minutes."
            severity = SignalSeverity.MEDIUM
            usefulness = 0.84
        elif duration >= 2700 and any(
            term in combined for term in ("code", "devenv", "rider", "unity", "blender")
        ):
            kind = "focus-session"
            title = "Long focus session"
            generic_summary = "A non-sensitive creative or development app has been continuously focused for 45 minutes."
            severity = SignalSeverity.LOW
            usefulness = 0.83
        if not kind:
            return None
        bucket = datetime.now(UTC).strftime("%Y%m%d%H")
        candidate = f"{kind}:{process}:{bucket}"
        if candidate == self._last_candidate:
            return None
        self._last_candidate = candidate
        signal = SignalCreate(
            source="desktop",
            kind=kind,
            severity=severity,
            title=title,
            summary=generic_summary,
            evidence={
                "redacted": True,
                "usefulness_score": usefulness,
                "active_for_seconds": round(duration, 1),
                "process_class": "development" if kind == "focus-session" else "general",
            },
            entity_keys=["local-desktop", kind],
            dedup_key=candidate,
        )
        if self.proactive is None:
            return signal.model_dump(mode="json")
        return await self.proactive.ingest(signal)

    async def _observe_loop(self) -> None:
        while self._running:
            try:
                await self.observe_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(15)

    def interruption_context(self, activity: dict[str, Any]) -> str | None:
        latest = activity.get("latest") or {}
        combined = f"{latest.get('process', '')} {latest.get('window', '')}".casefold()
        if any(term in combined for term in self.sensitive_processes):
            return "sensitive-context"
        if any(term in combined for term in self.interrupting_processes):
            return "call-presentation-or-media"
        return None
