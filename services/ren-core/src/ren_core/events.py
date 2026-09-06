from __future__ import annotations

import asyncio
from collections.abc import Callable
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    from fastapi import WebSocket


@dataclass(slots=True)
class ShellClient:
    websocket: WebSocket
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    can_execute_tools: bool = False


@dataclass(slots=True)
class PendingShellRequest:
    executor_key: int
    future: asyncio.Future[dict[str, Any]]


class EventHub:
    def __init__(self, *, send_timeout: float = 5.0) -> None:
        self._send_timeout = send_timeout
        self._shells: set[int] = set()
        self._clients: dict[int, ShellClient] = {}
        self._pending: dict[str, PendingShellRequest] = {}
        self._guard = asyncio.Lock()
        self._tool_shell_ready: Callable[[], None] | None = None
        # Volatile by design: this never enters the memory database or writes
        # screenshots. It gives agents recent local activity without creating a
        # permanent surveillance log.
        self._desktop_activity: deque[dict[str, Any]] = deque(maxlen=120)

    def set_tool_shell_ready_callback(self, callback: Callable[[], None]) -> None:
        self._tool_shell_ready = callback

    async def attach(self, websocket: WebSocket) -> int:
        await websocket.accept()
        key = id(websocket)
        async with self._guard:
            self._shells.add(key)
            self._clients[key] = ShellClient(websocket)
        await self.send_to(key, {"type": "core.ready", "payload": {}})
        return key

    async def detach(self, key: int) -> None:
        async with self._guard:
            self._shells.discard(key)
            self._clients.pop(key, None)
            abandoned = [
                request_id
                for request_id, pending in self._pending.items()
                if pending.executor_key == key
            ]
            for request_id in abandoned:
                pending = self._pending.pop(request_id)
                if not pending.future.done():
                    pending.future.set_exception(
                        RuntimeError("Ren Shell tool bridge disconnected")
                    )

    async def receive(self, key: int, message: dict[str, Any]) -> None:
        if message.get("type") == "shell.hello":
            client = self._clients.get(key)
            if client is not None:
                capabilities = message.get("capabilities") or {}
                client.can_execute_tools = bool(capabilities.get("tools"))
                if client.can_execute_tools and self._tool_shell_ready is not None:
                    self._tool_shell_ready()
            return
        if message.get("type") == "desktop.activity":
            client = self._clients.get(key)
            if client is None or not client.can_execute_tools:
                return
            payload = message.get("payload") or {}
            if isinstance(payload, dict):
                activity = self._sanitize_desktop_activity(payload)
                if activity is not None:
                    previous = self._desktop_activity[-1] if self._desktop_activity else None
                    if previous is None or self._activity_identity(previous) != self._activity_identity(activity):
                        if previous is not None:
                            previous["ended_at"] = activity["observed_at"]
                            previous["duration_seconds"] = self._duration_seconds(
                                previous.get("started_at") or previous.get("observed_at"),
                                activity["observed_at"],
                            )
                        activity["started_at"] = activity["observed_at"]
                        self._desktop_activity.append(activity)
                    else:
                        # Refresh the observation time without filling the ring
                        # with identical foreground-window heartbeats.
                        activity["started_at"] = previous.get(
                            "started_at", previous["observed_at"]
                        )
                        self._desktop_activity[-1] = activity
            return
        if message.get("type") != "tool.result":
            return
        request_id = str(message.get("request_id", ""))
        pending = self._pending.get(request_id)
        if pending is None or pending.executor_key != key:
            return
        self._pending.pop(request_id, None)
        if not pending.future.done():
            pending.future.set_result(message.get("payload", {}))

    async def broadcast(self, message: dict[str, Any]) -> None:
        clients = list(self._clients.items())
        results = await asyncio.gather(
            *(self.send_to(key, message) for key, _ in clients),
            return_exceptions=True,
        )
        for (key, _), result in zip(clients, results, strict=True):
            if isinstance(result, BaseException):
                await self.detach(key)

    async def send_to(self, key: int, message: dict[str, Any]) -> None:
        client = self._clients.get(key)
        if client is None:
            raise RuntimeError("No Ren Shell is connected")
        # Include lock contention in the deadline: an unresponsive local
        # client must not freeze agent events, timers or graceful shutdown.
        async with asyncio.timeout(self._send_timeout):
            async with client.send_lock:
                await client.websocket.send_json(message)

    async def request_shell(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        timeout: float = 15,
    ) -> dict[str, Any]:
        deadline = asyncio.get_running_loop().time() + 10  # grace period
        while True:
            executors = [
                (key, client)
                for key, client in self._clients.items()
                if client.can_execute_tools
            ]
            if executors:
                break
            if asyncio.get_running_loop().time() >= deadline:
                raise RuntimeError("Ren Shell tool bridge is not ready")
            await asyncio.sleep(0.25)
        request_id = str(uuid4())
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        key = executors[0][0]
        self._pending[request_id] = PendingShellRequest(key, future)
        try:
            await self.send_to(
                key,
                {
                    "type": "tool.request",
                    "request_id": request_id,
                    "payload": {"name": tool_name, "arguments": arguments},
                },
            )
            return await asyncio.wait_for(future, timeout=timeout)
        finally:
            self._pending.pop(request_id, None)

    @property
    def connected_shells(self) -> int:
        return len(self._clients)

    @property
    def connected_tool_shells(self) -> int:
        return sum(1 for client in self._clients.values() if client.can_execute_tools)

    def desktop_activity(self, limit: int = 20) -> dict[str, Any]:
        count = max(1, min(int(limit), 120))
        items = list(self._desktop_activity)[-count:]
        latest = items[-1] if items else None
        now = datetime.now(UTC)
        observed_at = self._parse_time(latest.get("observed_at")) if latest else None
        started_at = self._parse_time(latest.get("started_at")) if latest else None
        freshness_seconds = (
            max(0.0, (now - observed_at).total_seconds())
            if observed_at is not None
            else None
        )
        is_stale = freshness_seconds is None or freshness_seconds > 45
        shell_connected = self.connected_tool_shells > 0
        active_until = observed_at if is_stale or not shell_connected else now
        active_for_seconds = (
            max(0.0, (active_until - started_at).total_seconds())
            if active_until is not None and started_at is not None
            else None
        )
        recent_processes: list[str] = []
        for item in reversed(items):
            process = str(item.get("process") or "")
            if process and process not in recent_processes:
                recent_processes.append(process)
            if len(recent_processes) >= 8:
                break
        current = None
        if latest is not None:
            current = {
                "process": latest.get("process"),
                "process_id": latest.get("process_id"),
                "window": latest.get("window"),
                "focus": latest.get("focus"),
            }
        return {
            "ok": True,
            "volatile": True,
            "persisted": False,
            "captures_images": False,
            "items": items,
            "latest": latest,
            "summary": {
                "aware": latest is not None and not is_stale and shell_connected,
                "has_observation": latest is not None,
                "is_stale": is_stale,
                "freshness_seconds": freshness_seconds,
                "current_started_at": latest.get("started_at") if latest else None,
                "last_observed_at": latest.get("observed_at") if latest else None,
                "active_for_seconds": active_for_seconds,
                "current": current,
                "recent_processes": recent_processes,
                "activity_changes": max(0, len(items) - 1),
                "shell_connected": shell_connected,
            },
        }

    @staticmethod
    def _sanitize_desktop_activity(payload: dict[str, Any]) -> dict[str, Any] | None:
        process = str(payload.get("process") or "")[:120]
        window = str(payload.get("window") or "")[:500]
        if not process and not window:
            return None
        focus = payload.get("focus") or {}
        if not isinstance(focus, dict):
            focus = {}
        cursor = payload.get("cursor") or {}
        if not isinstance(cursor, dict):
            cursor = {}
        try:
            process_id = int(payload.get("process_id") or 0)
        except (TypeError, ValueError):
            process_id = 0
        try:
            cursor_x = int(cursor.get("x") or 0)
            cursor_y = int(cursor.get("y") or 0)
        except (TypeError, ValueError):
            cursor_x = cursor_y = 0
        return {
            "observed_at": str(
                payload.get("observed_at") or datetime.now(UTC).isoformat()
            )[:80],
            "process": process,
            "process_id": process_id,
            "window": window,
            "focus": {
                "name": str(focus.get("name") or "")[:300],
                "control_type": str(focus.get("control_type") or "")[:80],
                "automation_id": str(focus.get("automation_id") or "")[:160],
            },
            "cursor": {"x": cursor_x, "y": cursor_y},
        }

    @staticmethod
    def _activity_identity(activity: dict[str, Any]) -> tuple[Any, ...]:
        focus = activity.get("focus") or {}
        return (
            activity.get("process_id"),
            activity.get("window"),
            focus.get("name"),
            focus.get("control_type"),
            focus.get("automation_id"),
        )

    @staticmethod
    def _parse_time(value: Any) -> datetime | None:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    @classmethod
    def _duration_seconds(cls, start: Any, end: Any) -> float | None:
        started_at = cls._parse_time(start)
        ended_at = cls._parse_time(end)
        if started_at is None or ended_at is None:
            return None
        return max(0.0, (ended_at - started_at).total_seconds())
