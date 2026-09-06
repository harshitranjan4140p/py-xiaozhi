import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from ren_core.ambient import AmbientObserver
from ren_core.events import EventHub


class FakeSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def accept(self) -> None:
        pass

    async def send_json(self, message: dict[str, Any]) -> None:
        self.sent.append(message)


@pytest.mark.asyncio
async def test_stalled_observer_does_not_freeze_broadcast_or_executor() -> None:
    hub = EventHub(send_timeout=0.02)
    stalled = FakeSocket()
    healthy = FakeSocket()
    stalled_key = await hub.attach(stalled)
    await hub.attach(healthy)

    async def never_send(message: dict[str, Any]) -> None:
        await asyncio.Event().wait()

    stalled.send_json = never_send
    await asyncio.wait_for(hub.broadcast({"type": "test"}), timeout=0.5)
    assert healthy.sent[-1] == {"type": "test"}
    assert stalled_key not in hub._clients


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


@pytest.mark.asyncio
async def test_tool_result_must_come_from_the_assigned_executor() -> None:
    hub = EventHub()
    executor = FakeSocket()
    observer = FakeSocket()
    executor_key = await hub.attach(executor)  # type: ignore[arg-type]
    observer_key = await hub.attach(observer)  # type: ignore[arg-type]
    await hub.receive(
        executor_key, {"type": "shell.hello", "capabilities": {"tools": True}}
    )

    request = asyncio.create_task(hub.request_shell("ren.screen.context", {}))
    await asyncio.sleep(0)
    request_id = executor.sent[-1]["request_id"]
    await hub.receive(
        observer_key,
        {"type": "tool.result", "request_id": request_id, "payload": {"forged": True}},
    )
    assert not request.done()

    await hub.receive(
        executor_key,
        {"type": "tool.result", "request_id": request_id, "payload": {"ok": True}},
    )
    assert await request == {"ok": True}


@pytest.mark.asyncio
async def test_executor_disconnect_fails_its_pending_request_immediately() -> None:
    hub = EventHub()
    executor = FakeSocket()
    executor_key = await hub.attach(executor)  # type: ignore[arg-type]
    await hub.receive(
        executor_key, {"type": "shell.hello", "capabilities": {"tools": True}}
    )

    request = asyncio.create_task(
        hub.request_shell("ren.screen.context", {}, timeout=30)
    )
    await asyncio.sleep(0)
    await hub.detach(executor_key)

    with pytest.raises(RuntimeError, match="disconnected"):
        await asyncio.wait_for(request, timeout=0.5)


@pytest.mark.asyncio
async def test_request_shell_grace_waits_for_tool_shell() -> None:
    """When no tool shell is connected, request_shell should wait up to 10s
    for one to appear before raising RuntimeError."""
    hub = EventHub()
    # No executor attached; can_execute_tools stays False
    fake = FakeSocket()
    key = await hub.attach(fake)
    # No shell.hello → can_execute_tools is False
    try:
        await hub.request_shell("ren.screen.context", {})
        assert False, "Should have raised RuntimeError"
    except RuntimeError as exc:
        assert "not ready" in str(exc).lower()
    await hub.detach(key)


@pytest.mark.asyncio
async def test_request_shell_proceeds_when_tool_shell_attaches_during_wait() -> None:
    """If a tool shell sends shell.hello while request_shell is waiting,
    the call should proceed immediately without timing out."""
    hub = EventHub()
    fake = FakeSocket()
    key = await hub.attach(fake)

    # Start the request in one task; in another, attach a tool shell halfway through
    wait_task = asyncio.create_task(hub.request_shell("ren.screen.context", {}))
    # Simulate the shell connecting after 0.5s
    await asyncio.sleep(0.5)
    await hub.receive(
        key,
        {"type": "shell.hello", "capabilities": {"tools": True}},
    )
    # Wait until the tool.request is actually dispatched to the attached
    # shell, then answer it like a real tool executor would.
    for _ in range(100):
        if any(message.get("type") == "tool.request" for message in fake.sent):
            break
        await asyncio.sleep(0.05)
    tool_request = fake.sent[-1]
    assert tool_request["type"] == "tool.request"
    await hub.receive(
        key,
        {
            "type": "tool.result",
            "request_id": tool_request["request_id"],
            "payload": {"ok": True},
        },
    )
    result = await asyncio.wait_for(wait_task, timeout=5)
    assert result == {"ok": True}
    await hub.detach(key)


@pytest.mark.asyncio
async def test_desktop_activity_is_bounded_sanitized_and_volatile() -> None:
    hub = EventHub()
    socket = FakeSocket()
    key = await hub.attach(socket)  # type: ignore[arg-type]
    await hub.receive(key, {"type": "shell.hello", "capabilities": {"tools": True}})
    await hub.receive(
        key,
        {
            "type": "desktop.activity",
            "payload": {
                "observed_at": "2026-08-25T12:00:00+00:00",
                "process": "code.exe",
                "process_id": 42,
                "window": "Ren AI - Visual Studio Code",
                "focus": {
                    "name": "Editor",
                    "control_type": "Document",
                    "automation_id": "workbench.editors",
                    "value": "must not be retained",
                },
                "cursor": {"x": 1200, "y": 500},
                "screenshot": "must not be retained",
            },
        },
    )
    activity = hub.desktop_activity(10)
    assert activity["volatile"] is True
    assert activity["persisted"] is False
    assert activity["captures_images"] is False
    assert activity["latest"]["process"] == "code.exe"
    assert activity["latest"]["cursor"] == {"x": 1200, "y": 500}
    assert "value" not in activity["latest"]["focus"]
    assert "screenshot" not in activity["latest"]
    assert activity["summary"]["has_observation"] is True
    assert activity["summary"]["current"]["process"] == "code.exe"
    await hub.detach(key)


@pytest.mark.asyncio
async def test_desktop_activity_tracks_episodes_without_heartbeat_noise() -> None:
    hub = EventHub()
    socket = FakeSocket()
    key = await hub.attach(socket)  # type: ignore[arg-type]
    await hub.receive(key, {"type": "shell.hello", "capabilities": {"tools": True}})
    now = datetime.now(UTC)

    async def observe(seconds_ago: int, process: str, process_id: int) -> None:
        await hub.receive(
            key,
            {
                "type": "desktop.activity",
                "payload": {
                    "observed_at": (now - timedelta(seconds=seconds_ago)).isoformat(),
                    "process": process,
                    "process_id": process_id,
                    "window": f"{process} window",
                    "focus": {"name": "Editor", "control_type": "Document"},
                },
            },
        )

    await observe(20, "code.exe", 42)
    await observe(10, "code.exe", 42)
    await observe(0, "powershell.exe", 84)

    activity = hub.desktop_activity(10)
    assert len(activity["items"]) == 2
    assert activity["items"][0]["started_at"] == (now - timedelta(seconds=20)).isoformat()
    assert activity["items"][0]["duration_seconds"] == pytest.approx(20.0)
    assert activity["summary"]["aware"] is True
    assert activity["summary"]["recent_processes"] == ["powershell.exe", "code.exe"]
    assert activity["summary"]["activity_changes"] == 1
    await hub.detach(key)


@pytest.mark.asyncio
async def test_ambient_awareness_is_local_semantic_metadata_only() -> None:
    hub = EventHub()
    observer = AmbientObserver(hub)
    socket = FakeSocket()
    key = await hub.attach(socket)  # type: ignore[arg-type]
    await hub.receive(key, {"type": "shell.hello", "capabilities": {"tools": True}})
    await observer.start()
    await hub.receive(
        key,
        {
            "type": "desktop.activity",
            "payload": {
                "process": "code.exe",
                "process_id": 42,
                "window": "Ren AI",
                "focus": {"name": "Editor", "control_type": "Document"},
            },
        },
    )

    awareness = observer.latest_scene()

    assert awareness is not None
    assert awareness["source"] == "local-semantic-desktop-activity"
    assert awareness["volatile"] is True
    assert awareness["persisted"] is False
    assert awareness["captures_images"] is False
    assert awareness["summary"]["current"]["process"] == "code.exe"
    await observer.stop()
    assert observer.latest_scene() is None
    await hub.detach(key)
