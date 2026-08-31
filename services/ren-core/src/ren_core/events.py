from __future__ import annotations

import asyncio
from collections.abc import Callable
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from fastapi import WebSocket


@dataclass(slots=True)
class ShellClient:
    websocket: WebSocket
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    can_execute_tools: bool = False


class EventHub:
    def __init__(self) -> None:
        self._shells: set[int] = set()
        self._clients: dict[int, ShellClient] = {}
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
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
                        self._desktop_activity.append(activity)
                    else:
                        # Refresh the observation time without filling the ring
                        # with identical foreground-window heartbeats.
                        self._desktop_activity[-1] = activity
            return
        if message.get("type") != "tool.result":
            return
        request_id = str(message.get("request_id", ""))
        future = self._pending.pop(request_id, None)
        if future and not future.done():
            future.set_result(message.get("payload", {}))

    async def broadcast(self, message: dict[str, Any]) -> None:
        clients = list(self._clients.items())
        for key, _ in clients:
            try:
                await self.send_to(key, message)
            except Exception:
                await self.detach(key)

    async def send_to(self, key: int, message: dict[str, Any]) -> None:
        client = self._clients.get(key)
        if client is None:
            raise RuntimeError("No Ren Shell is connected")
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
        self._pending[request_id] = future
        key = executors[0][0]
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
        return {
            "ok": True,
            "volatile": True,
            "persisted": False,
            "captures_images": False,
            "items": items,
            "latest": items[-1] if items else None,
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
