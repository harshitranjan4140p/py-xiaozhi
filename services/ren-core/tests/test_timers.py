import asyncio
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
