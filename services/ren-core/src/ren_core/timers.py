from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from .database import Database
from .events import EventHub
from .models import TimerCreate, TimerRecord, TimerState


TimerNotifier = Callable[[TimerRecord], Awaitable[None]]


class TimerService:
    """Persistent, model-free timers that survive Ren restarts."""

    def __init__(self, database: Database, events: EventHub) -> None:
        self.db = database
        self.events = events
        self._notifier: TimerNotifier | None = None
        self._worker_task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._stopping = False

    def set_notifier(self, notifier: TimerNotifier) -> None:
        self._notifier = notifier

    async def start(self) -> None:
        if self._worker_task is not None and not self._worker_task.done():
            return
        self._stopping = False
        self._worker_task = asyncio.create_task(
            self._supervise_worker(), name="ren-timers"
        )
        self._wake.set()

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._worker_task is not None:
            await self._worker_task
            self._worker_task = None

    async def create(self, create: TimerCreate) -> TimerRecord:
        now = datetime.now(UTC)
        due_at = (
            create.due_at.astimezone(UTC)
            if create.due_at is not None
            else now + timedelta(seconds=int(create.duration_seconds or 0))
        )
        record = TimerRecord(
            label=create.label.strip() or "Timer",
            source=create.source,
            due_at=due_at,
            created_at=now,
        )
        await self.db.execute(
            "INSERT INTO timers(id, label, source, state, due_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                record.id,
                record.label,
                record.source,
                record.state.value,
                record.due_at.isoformat(),
                record.created_at.isoformat(),
            ),
        )
        await self.db.audit(
            create.source,
            "timer.created",
            record.id,
            {
                "label": record.label,
                "duration_seconds": create.duration_seconds,
                "due_at": record.due_at.isoformat(),
            },
        )
        await self.events.broadcast(
            {"type": "timer.updated", "payload": record.model_dump(mode="json")}
        )
        self._wake.set()
        return record

    async def get(self, timer_id: str) -> TimerRecord | None:
        row = await self.db.fetch_one("SELECT * FROM timers WHERE id = ?", (timer_id,))
        return self._from_row(row) if row else None

    async def list(self, *, include_inactive: bool = False, limit: int = 50) -> list[TimerRecord]:
        where = "" if include_inactive else "WHERE state = 'active'"
        rows = await self.db.fetch_all(
            f"SELECT * FROM timers {where} ORDER BY due_at ASC LIMIT ?",
            (max(1, min(limit, 200)),),
        )
        return [self._from_row(row) for row in rows]

    async def cancel(self, timer_id: str, actor: str) -> TimerRecord:
        current = await self.get(timer_id)
        if current is None:
            raise KeyError("Timer not found")
        if current.state is not TimerState.ACTIVE:
            return current
        now = datetime.now(UTC)
        changed = await self.db.execute(
            "UPDATE timers SET state='cancelled', cancelled_at=? "
            "WHERE id=? AND state='active'",
            (now.isoformat(), timer_id),
        )
        updated = await self.get(timer_id)
        assert updated is not None
        if changed:
            await self.db.audit(actor, "timer.cancelled", timer_id, {})
            await self.events.broadcast(
                {"type": "timer.updated", "payload": updated.model_dump(mode="json")}
            )
        self._wake.set()
        return updated

    async def _worker(self) -> None:
        while not self._stopping:
            self._wake.clear()
            await self._fire_due()
            next_timer = await self.db.fetch_one(
                "SELECT due_at FROM timers WHERE state='active' ORDER BY due_at ASC LIMIT 1"
            )
            if self._stopping:
                break
            if next_timer is None:
                await self._wake.wait()
                continue
            due_at = datetime.fromisoformat(str(next_timer["due_at"]))
            delay = max(0.0, (due_at - datetime.now(UTC)).total_seconds())
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def _supervise_worker(self) -> None:
        backoff = 1.0
        while not self._stopping:
            try:
                await self._worker()
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                try:
                    await self.db.audit(
                        "runtime", "background.worker_restarted", "timers",
                        {"error": type(exc).__name__},
                    )
                except Exception:
                    pass
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def _fire_due(self) -> None:
        now = datetime.now(UTC)
        rows = await self.db.fetch_all(
            "SELECT * FROM timers WHERE state='active' AND due_at <= ? ORDER BY due_at ASC",
            (now.isoformat(),),
        )
        for row in rows:
            fired_at = datetime.now(UTC)
            changed = await self.db.execute(
                "UPDATE timers SET state='fired', fired_at=? "
                "WHERE id=? AND state='active'",
                (fired_at.isoformat(), row["id"]),
            )
            if not changed:
                continue
            fired = await self.get(str(row["id"]))
            assert fired is not None
            await self.db.audit(fired.source, "timer.fired", fired.id, {"label": fired.label})
            await self.events.broadcast(
                {"type": "timer.fired", "payload": fired.model_dump(mode="json")}
            )
            if self._notifier is not None:
                try:
                    await self._notifier(fired)
                except Exception as exc:
                    await self.db.audit(
                        "system",
                        "timer.notification_failed",
                        fired.id,
                        {"error": str(exc)},
                    )

    @staticmethod
    def _from_row(row: dict[str, Any]) -> TimerRecord:
        return TimerRecord(
            id=row["id"],
            label=row["label"],
            source=row["source"],
            state=TimerState(row["state"]),
            due_at=row["due_at"],
            created_at=row["created_at"],
            fired_at=row["fired_at"],
            cancelled_at=row["cancelled_at"],
        )
