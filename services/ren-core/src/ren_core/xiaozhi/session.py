from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

import websockets
from websockets.asyncio.client import ClientConnection
from websockets.exceptions import ConnectionClosed

from ren_core.models import AgentRole

from .identity import IdentityRecord


class ToolProvider(Protocol):
    async def configure_capabilities(
        self, role: AgentRole, capabilities: dict[str, Any]
    ) -> None: ...

    async def list_tools(self, role: AgentRole) -> list[dict[str, Any]]: ...

    async def call_tool(
        self, role: AgentRole, name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]: ...


JsonHandler = Callable[[AgentRole, dict[str, Any]], Awaitable[None]]
AudioHandler = Callable[[AgentRole, bytes], Awaitable[None]]

ROLE_INSTRUCTIONS = {
    AgentRole.PRESENCE: (
        "Ren's local memory is authoritative and is never sent to you automatically. "
        "At the start of every meaningful turn, call ren.context.query with the current "
        "topic before answering or acting. It returns stored facts, durable jobs, volatile "
        "desktop activity, cited research, and Ren's own persona block."
    ),
    AgentRole.OPERATOR: (
        "Ren's local memory is authoritative and is never sent to you automatically. "
        "ren.jobs.claim returns the full job plus a bounded local memory packet for its "
        "goal. Before planning, call ren.context.query with the job goal whenever prior "
        "decisions, preferences, or procedures could matter."
    ),
    AgentRole.MEMORY: (
        "Every internal trigger must begin with ren.memory.inbox.claim. Inspect each item "
        "with ren.context.query or the memory read tools before proposing, and finish every "
        "claimed batch with ren.memory.inbox.complete."
    ),
    AgentRole.RESEARCH: (
        "Each ren.research.missions.claim returns the assigned query, a privacy-filtered "
        "interest profile, and previous findings. Research only that mission and finish "
        "through ren.research.missions.complete or fail."
    ),
}


class XiaoZhiSession:
    def __init__(
        self,
        role: AgentRole,
        identity: IdentityRecord,
        tools: ToolProvider,
        on_json: JsonHandler,
        on_audio: AudioHandler,
    ) -> None:
        self.role = role
        self.identity = identity
        self.tools = tools
        self.on_json = on_json
        self.on_audio = on_audio
        self.connection: ClientConnection | None = None
        self.session_id = ""
        self.mcp_initialized = False
        self.listening = False
        self.speaking = False
        self.continuous_listening = False
        self.listening_mode = "auto"
        self.stt_messages = 0
        self.mcp_tool_calls = 0
        self.last_stt_text = ""
        self.last_tool_name = ""
        self._resume_after_response = False
        self._receive_task: asyncio.Task[None] | None = None
        self._send_lock = asyncio.Lock()

    @property
    def connected(self) -> bool:
        return self.connection is not None

    async def connect(self) -> None:
        if self.connected:
            return
        if not self.identity.websocket_url or not self.identity.websocket_token:
            raise RuntimeError("XiaoZhi endpoint is missing; refresh pairing first")
        headers = {
            "Authorization": f"Bearer {self.identity.websocket_token}",
            "Protocol-Version": "1",
            "Device-Id": self.identity.device_id,
            "Client-Id": self.identity.client_id,
        }
        self.connection = await websockets.connect(
            self.identity.websocket_url,
            additional_headers=headers,
            open_timeout=15,
            close_timeout=5,
            ping_interval=20,
            max_size=8 * 1024 * 1024,
        )
        await self._send_json(
            {
                "type": "hello",
                "version": 1,
                "features": {"mcp": True, "aec": False},
                "transport": "websocket",
                "audio_params": {
                    "format": "opus",
                    "sample_rate": 16000,
                    "channels": 1,
                    "frame_duration": 60,
                },
            }
        )
        raw = await asyncio.wait_for(self.connection.recv(), timeout=10)
        if not isinstance(raw, str):
            raise RuntimeError("XiaoZhi did not return a JSON hello")
        hello = json.loads(raw)
        if hello.get("type") != "hello":
            raise RuntimeError(f"Unexpected XiaoZhi handshake: {hello.get('type')}")
        self.session_id = str(hello.get("session_id") or "")
        await self.on_json(self.role, hello)
        self._receive_task = asyncio.create_task(
            self._receive_loop(), name=f"xiaozhi-{self.role.value}"
        )

    async def disconnect(self) -> None:
        self.listening = False
        self.speaking = False
        self.continuous_listening = False
        self._resume_after_response = False
        connection = self.connection
        self.connection = None
        if connection is not None:
            await connection.close()
        if self._receive_task is not None:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except asyncio.CancelledError:
                pass
            self._receive_task = None

    async def start_listening(
        self, mode: str = "auto", *, continuous: bool = True
    ) -> None:
        self.listening_mode = mode
        self.continuous_listening = continuous
        self._resume_after_response = False
        await self._send_listen_start()
        self.listening = True
        self.speaking = False

    async def _send_listen_start(self) -> None:
        await self._send_json(
            {
                "session_id": self.session_id,
                "type": "listen",
                "state": "start",
                "mode": self.listening_mode,
            }
        )

    async def stop_listening(self) -> None:
        self.continuous_listening = False
        self._resume_after_response = False
        await self._send_json(
            {"session_id": self.session_id, "type": "listen", "state": "stop"}
        )
        self.listening = False
        self.speaking = False

    async def finish_manual_turn(self, *, resume_mode: str | None = None) -> None:
        """Commit a push-to-talk utterance and optionally resume after its reply.

        XiaoZhi's manual mode is not finalized by silence. The reference client
        sends an explicit listen/stop when the talk button is released. Keeping
        this separate from stop_listening lets Presence resume its normal
        continuous mode after an internal notification is spoken.
        """
        await self._send_json(
            {"session_id": self.session_id, "type": "listen", "state": "stop"}
        )
        self.listening = False
        self.speaking = False
        self.continuous_listening = resume_mode is not None
        self._resume_after_response = resume_mode is not None
        if resume_mode is not None:
            self.listening_mode = resume_mode

    async def interrupt_speaking(self, reason: str = "user_interruption") -> None:
        """Abort TTS and resume an active auto conversation.

        XiaoZhi auto-stop mode closes the listening turn while TTS is playing.
        Its reference clients therefore send both abort and a fresh listen/start
        when the user interrupts.
        """
        await self._send_json(
            {
                "session_id": self.session_id,
                "type": "abort",
                "reason": reason,
            }
        )
        self.speaking = False
        if self.continuous_listening:
            if self.listening_mode != "realtime":
                await self._send_listen_start()
            self.listening = True
        else:
            self.listening = False

    async def trigger_text_probe(self, text: str) -> None:
        """Use the documented wake-word text field as a capability probe.

        XiaoZhi doesn't promise general text input. Ren records this as a probe,
        not as an assumed production capability.
        """
        await self._send_json(
            {
                "session_id": self.session_id,
                "type": "listen",
                "state": "detect",
                "text": text,
            }
        )

    async def send_audio(self, opus_frame: bytes) -> bool:
        # With AEC disabled XiaoZhi's reference state machine only captures in
        # LISTENING. Uploading speaker echo during TTS causes self-interruption.
        if not self.listening:
            return False
        connection = self.connection
        if connection is None:
            raise RuntimeError("XiaoZhi session is not connected")
        try:
            async with self._send_lock:
                await connection.send(opus_frame)
        except ConnectionClosed as exc:
            # A normal XiaoZhi turn can close its cloud socket before the local
            # microphone bridge observes the state update. Treat that race as a
            # reconnect signal instead of tearing down the local audio socket.
            self.connection = None
            self.listening = False
            self.speaking = False
            await self.on_json(
                self.role,
                {"type": "connection_error", "message": f"Audio channel closed: {exc}"},
            )
            return False
        return True

    async def _receive_loop(self) -> None:
        connection = self.connection
        if connection is None:
            return
        try:
            async for raw in connection:
                if isinstance(raw, bytes):
                    await self.on_audio(self.role, raw)
                    continue
                message = json.loads(raw)
                if message.get("type") == "stt":
                    self.stt_messages += 1
                    self.last_stt_text = str(message.get("text") or "")
                await self._handle_conversation_event(message)
                if message.get("type") == "mcp":
                    await self._handle_mcp(message.get("payload") or {})
                await self.on_json(self.role, message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.on_json(
                self.role, {"type": "connection_error", "message": str(exc)}
            )
        finally:
            self.connection = None
            self.listening = False
            self.speaking = False
            try:
                await self.on_json(
                    self.role, {"type": "connection_closed", "message": "XiaoZhi session closed"}
                )
            except Exception:
                pass

    async def _handle_conversation_event(self, message: dict[str, Any]) -> None:
        if message.get("type") != "tts":
            return
        state = message.get("state")
        if state == "start":
            self.speaking = True
            # Realtime is only valid when the client has working AEC. Ren
            # currently advertises AEC=false, so auto mode pauses capture.
            self.listening = bool(
                not self._resume_after_response
                and self.continuous_listening
                and self.listening_mode == "realtime"
            )
        elif state == "stop":
            self.speaking = False
            if not self.continuous_listening:
                self.listening = False
                return
            if self._resume_after_response:
                self._resume_after_response = False
                await self._send_listen_start()
                self.listening = True
                return
            # This is the missing transition that caused Ren to accept only
            # one sentence. Auto-stop requires a new listen/start after TTS.
            if self.listening_mode != "realtime" and not self.listening:
                await self._send_listen_start()
            self.listening = True

    async def _handle_mcp(self, payload: dict[str, Any]) -> None:
        method = payload.get("method")
        request_id = payload.get("id")
        if request_id is None:
            return
        try:
            if method == "initialize":
                params = payload.get("params") or {}
                capabilities = dict(params.get("capabilities") or {})
                capabilities["_ren_identity"] = {
                    "device_id": self.identity.device_id,
                    "client_id": self.identity.client_id,
                }
                await self.tools.configure_capabilities(self.role, capabilities)
                self.mcp_initialized = True
                result: dict[str, Any] = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": f"ren-{self.role.value}", "version": "0.1.0"},
                    "instructions": ROLE_INSTRUCTIONS[self.role],
                }
            elif method == "tools/list":
                result = {"tools": await self.tools.list_tools(self.role)}
            elif method == "tools/call":
                params = payload.get("params") or {}
                self.mcp_tool_calls += 1
                self.last_tool_name = str(params.get("name") or "")
                result = await self.tools.call_tool(
                    self.role,
                    str(params.get("name") or ""),
                    params.get("arguments") or {},
                )
            else:
                await self._send_mcp(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {"code": -32601, "message": f"Unknown method: {method}"},
                    }
                )
                return
            await self._send_mcp(
                {"jsonrpc": "2.0", "id": request_id, "result": result}
            )
        except Exception as exc:
            await self._send_mcp(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32000, "message": str(exc)},
                }
            )

    async def _send_mcp(self, payload: dict[str, Any]) -> None:
        await self._send_json(
            {"session_id": self.session_id, "type": "mcp", "payload": payload}
        )

    async def _send_json(self, payload: dict[str, Any]) -> None:
        connection = self.connection
        if connection is None:
            raise RuntimeError("XiaoZhi session is not connected")
        async with self._send_lock:
            await connection.send(json.dumps(payload, ensure_ascii=False))
