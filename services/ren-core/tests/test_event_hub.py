import asyncio
from typing import Any

import pytest

from ren_core.events import EventHub


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def accept(self) -> None:
        pass

    async def send_json(self, message: dict[str, Any]) -> None:
        self.sent.append(message)


@pytest.mark.asyncio
async def test_tool_requests_only_go_to_declared_shell_executor() -> None:
    hub = EventHub()
    observer = FakeSocket()
    executor = FakeSocket()
    observer_key = await hub.attach(observer)  # type: ignore[arg-type]
    executor_key = await hub.attach(executor)  # type: ignore[arg-type]
    await hub.receive(
        executor_key,
        {"type": "shell.hello", "capabilities": {"tools": True}},
    )

    request = asyncio.create_task(hub.request_shell("ren.screen.context", {}))
    await asyncio.sleep(0)
    tool_request = executor.sent[-1]
    assert tool_request["type"] == "tool.request"
    assert not any(message.get("type") == "tool.request" for message in observer.sent)

    await hub.receive(
        executor_key,
        {
            "type": "tool.result",
            "request_id": tool_request["request_id"],
            "payload": {"ok": True},
        },
    )
    assert await request == {"ok": True}
    assert hub.connected_shells == 2
    assert hub.connected_tool_shells == 1
    await hub.detach(observer_key)
