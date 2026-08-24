from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from collections.abc import Callable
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
        executors = [
            (key, client)
            for key, client in self._clients.items()
            if client.can_execute_tools
        ]
        if not executors:
            raise RuntimeError("Ren Shell tool bridge is not ready")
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
