import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.models import TimerCreate, TimerState
from ren_core.timers import TimerService


@pytest.mark.asyncio
async def test_timer_fires_and_notifies(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    timers = TimerService(database, EventHub())
    fired = asyncio.Event()

    async def notify(_timer) -> None:
        fired.set()

    timers.set_notifier(notify)
    await timers.start()
    try:
        timer = await timers.create(
            TimerCreate(label="Tea", duration_seconds=1, source="presence")
        )
        await asyncio.wait_for(fired.wait(), timeout=3)
        updated = await timers.get(timer.id)
        assert updated is not None
        assert updated.state is TimerState.FIRED
        assert updated.fired_at is not None
    finally:
        await timers.stop()


@pytest.mark.asyncio
async def test_timer_cancel_is_persistent(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    timers = TimerService(database, EventHub())
    timer = await timers.create(
        TimerCreate(label="Cancel me", duration_seconds=60, source="presence")
    )
    cancelled = await timers.cancel(timer.id, actor="user")
    assert cancelled.state is TimerState.CANCELLED
    assert cancelled.cancelled_at is not None
    assert await timers.list() == []


@pytest.mark.asyncio
async def test_absolute_scheduled_reminder_fires(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    timers = TimerService(database, EventHub())
    fired = asyncio.Event()

    async def notify(_timer) -> None:
        fired.set()

    timers.set_notifier(notify)
    await timers.start()
    try:
        timer = await timers.create(
            TimerCreate(
                label="Scheduled reminder",
                due_at=datetime.now(UTC) + timedelta(seconds=1),
                source="presence",
            )
        )
        await asyncio.wait_for(fired.wait(), timeout=3)
        updated = await timers.get(timer.id)
        assert updated is not None
        assert updated.state is TimerState.FIRED
    finally:
        await timers.stop()


def test_timer_requires_exactly_one_timezone_aware_schedule() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        TimerCreate(label="Missing schedule")
    with pytest.raises(ValueError, match="timezone offset"):
        TimerCreate(label="Naive schedule", due_at=datetime.now())
    with pytest.raises(ValueError, match="exactly one"):
        TimerCreate(
            label="Ambiguous schedule",
            duration_seconds=60,
            due_at=datetime.now(UTC) + timedelta(minutes=5),
        )


@pytest.mark.asyncio
async def test_timer_worker_recovers_after_unexpected_failure(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    timers = TimerService(database, EventHub())
    original = timers._fire_due
    recovered = asyncio.Event()
    calls = 0

    async def flaky_fire_due() -> None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("transient database fault")
        recovered.set()
        await original()

    timers._fire_due = flaky_fire_due  # type: ignore[method-assign]
    await timers.start()
    try:
        await asyncio.wait_for(recovered.wait(), timeout=2.0)
        assert calls >= 2
        rows = await database.fetch_all(
            "SELECT * FROM audit_log WHERE action='background.worker_restarted'"
        )
        assert any(row["subject"] == "timers" for row in rows)
    finally:
        await timers.stop()
