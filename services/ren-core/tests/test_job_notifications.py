from unittest.mock import AsyncMock

import pytest

from ren_core.models import JobRecord
from ren_core.xiaozhi.manager import XiaoZhiManager


@pytest.mark.asyncio
async def test_delayed_notifications_target_their_own_job():
    manager = object.__new__(XiaoZhiManager)
    manager._notify_presence_with_retry = AsyncMock()
    first = JobRecord(goal="First task")
    second = JobRecord(goal="Second task")
    await manager.notify_job_result(second)
    await manager.notify_job_result(first)
    messages = [call.args[0] for call in manager._notify_presence_with_retry.await_args_list]
    assert second.id in messages[0] and first.id not in messages[0]
    assert first.id in messages[1] and second.id not in messages[1]
    assert all("ren.jobs.status" in message and "unverified" in message for message in messages)
