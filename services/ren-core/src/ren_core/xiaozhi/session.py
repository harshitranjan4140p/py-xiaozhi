from __future__ import annotations

import asyncio
import json
import re
from collections import OrderedDict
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

    async def prefetch_context(self, role: AgentRole, query: str) -> None: ...

    async def normalize_transcript(
        self, role: AgentRole, text: str
    ) -> tuple[str, list[str]]: ...

    async def record_speech_metric(
        self, role: AgentRole, metric: dict[str, Any]
    ) -> None: ...


JsonHandler = Callable[[AgentRole, dict[str, Any]], Awaitable[None]]
AudioHandler = Callable[[AgentRole, bytes], Awaitable[None]]

ROLE_INSTRUCTIONS = {
    AgentRole.PRESENCE: (
        "Respond to ordinary microphone conversation without requiring a wake word. "
        "Never comment on silence or "
        "announce that you are leaving. Treat Wren, Rain, and रेन as likely ASR "
        "renderings of Ren when used as an opening address. Understand Indian English, "
        "Hindi, and Hinglish code-switching and preserve Indian proper nouns. "
        "Ren's local memory is authoritative and is never sent to you automatically. "
        "At the start of every meaningful turn, call ren.context.query with the current "
        "topic before answering or acting. It returns stored facts, durable jobs, volatile "
        "desktop activity, cited research, and Ren's own persona block. The desktop "
        "provider is Ren's always-on local awareness of the active app, window, and "
        "focused control. Use it when relevant, but never treat it as user intent. "
        "When asked for your view and the persona block has no topical stance, call "
        "ren.persona.opinion.resolve; admit uncertainty while research is pending. "
        "For a user action, call the exact tool immediately instead of describing how. "
        "If a tool reports invalid arguments, correct them and retry once. Delegate only "
        "work that is genuinely long-running; remain available while it runs."
    ),
    AgentRole.OPERATOR: (
        "Ren's local memory is authoritative and is never sent to you automatically. "
        "ren.jobs.claim returns the full job plus a bounded local memory packet for its "
        "goal. Before planning, call ren.context.query with the job goal whenever prior "
        "decisions, preferences, or procedures could matter."
    ),
    AgentRole.MEMORY: (
        "Every internal trigger must begin with ren.memory.inbox.claim with limit eight. Inspect each item "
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
        *,
        wake_words: tuple[str, ...] = (),
        asr_provider: str = "xiaozhi-cloud-auto",
        asr_languages: tuple[str, ...] = ("en-IN", "hi-IN"),
        transcript_replacements: tuple[tuple[str, str], ...] = (),
    ) -> None:
        self.role = role
        self.identity = identity
        self.tools = tools
        self.on_json = on_json
        self.on_audio = on_audio
        self.wake_words = tuple(word.casefold().strip() for word in wake_words if word.strip())
        self.asr_provider = asr_provider
        self.asr_languages = asr_languages
        self.transcript_replacements = transcript_replacements
        self.connection: ClientConnection | None = None
        self.session_id = ""
        self.mcp_initialized = False
        self.listening = False
        self.speaking = False
        self.continuous_listening = False
        self.listening_mode = "auto"
        self.stt_messages = 0
        self.ignored_stt_messages = 0
        self.mcp_tool_calls = 0
        self.mcp_tool_failures = 0
        self.last_stt_text = ""
        self.last_tool_name = ""
        self.last_tool_error = ""
        self.last_asr_language = ""
        self.last_asr_confidence: float | None = None
        self.last_asr_latency_ms: float | None = None
        self._resume_after_response = False
        self._wake_authorized = not self.wake_words
        self._response_authorized = False
        self._suppress_response = False
        self._receive_task: asyncio.Task[None] | None = None
        self._watchdog_task: asyncio.Task[None] | None = None
        self._tool_tasks: set[asyncio.Task[None]] = set()
        self._tool_lock = asyncio.Lock()
        self._mcp_tool_cache: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._send_lock = asyncio.Lock()
        self._listen_started_at = 0.0
        self._local_wake_word = ""
        self._last_tts_audio_at = 0.0
        self._speaking_started_at = 0.0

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
        connection = await websockets.connect(
            self.identity.websocket_url,
            additional_headers=headers,
            open_timeout=15,
            close_timeout=5,
            ping_interval=20,
            max_size=8 * 1024 * 1024,
        )
        self.connection = connection
        try:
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
            raw = await asyncio.wait_for(connection.recv(), timeout=10)
            if not isinstance(raw, str):
                raise RuntimeError("XiaoZhi did not return a JSON hello")
            hello = json.loads(raw)
            if hello.get("type") != "hello":
                raise RuntimeError(
                    f"Unexpected XiaoZhi handshake: {hello.get('type')}"
                )
            self.session_id = str(hello.get("session_id") or "")
            await self.on_json(self.role, hello)
            self._receive_task = asyncio.create_task(
                self._receive_loop(), name=f"xiaozhi-{self.role.value}"
            )
            self._watchdog_task = asyncio.create_task(
                self._watch_speech(), name=f"speech-watchdog-{self.role.value}"
            )
        except BaseException:
            self.connection = None
            self.session_id = ""
            self.mcp_initialized = False
            try:
                await connection.close()
            except BaseException:
                pass
            raise

    async def disconnect(self) -> None:
        self.listening = False
        self.speaking = False
        self.continuous_listening = False
        self._resume_after_response = False
        self._response_authorized = False
        if self._watchdog_task is not None:
            self._watchdog_task.cancel()
            await asyncio.gather(self._watchdog_task, return_exceptions=True)
            self._watchdog_task = None
        connection = self.connection
        self.connection = None
        try:
            if connection is not None:
                await connection.close()
        finally:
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
        self._wake_authorized = not self.wake_words
        self._response_authorized = False
        self._suppress_response = False
        await self._send_listen_start()
        self.listening = True
        self.speaking = False

    async def _send_listen_start(self) -> None:
        self._listen_started_at = asyncio.get_running_loop().time()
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
        self._response_authorized = False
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
        self._response_authorized = False
        await self.on_json(
            self.role,
            {"type": "tts", "state": "stop", "reason": reason, "_interrupted": True},
        )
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
        # Text probes are trusted local system turns (timers, alerts, completed
        # jobs), so they intentionally bypass the spoken wake-word gate.
        self._wake_authorized = True
        self._response_authorized = True
        self._suppress_response = False
        await self._send_json(
            {
                "session_id": self.session_id,
                "type": "listen",
                "state": "detect",
                "text": text,
            }
        )

    def authorize_local_wake(self, keyword: str = "Ren") -> None:
        """Trust a wake event emitted by Ren Shell's on-device detector."""
        self._wake_authorized = True
        self._suppress_response = False
        self._local_wake_word = keyword[:40]

    def check_speaking_watchdog(self) -> bool:
        """If speech playback has stalled or TTS stop was dropped, recover listening."""
        if not self.speaking:
            return False
        now = asyncio.get_running_loop().time()
        if (now - self._last_tts_audio_at) > 10.0 and (now - self._speaking_started_at) > 10.0:
            self.speaking = False
            return True
        return False

    async def _recover_stalled_speech(self) -> None:
        if self.check_speaking_watchdog():
            message = {
                "type": "tts", "state": "stop",
                "reason": "speaking_timeout", "_watchdog": True,
            }
            # Use the normal stop transition, including manual-notification
            # resume and wake authorization reset. Send listen/start before
            # accepting the next microphone frame.
            await self._handle_conversation_event(message)
            await self.on_json(self.role, message)

    async def _watch_speech(self) -> None:
        try:
            while self.connected:
                await asyncio.sleep(1)
                await self._recover_stalled_speech()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.on_json(
                self.role, {"type": "connection_error", "message": str(exc)}
            )

    async def send_audio(self, opus_frame: bytes) -> bool:

        # With AEC disabled XiaoZhi's reference state machine only captures in
        # LISTENING. Uploading speaker echo during TTS causes self-interruption.
        if not self.listening:
            return False
        connection = self.connection
        if connection is None:
            return False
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
        terminal_event_sent = False
        try:
            async for raw in connection:
                if isinstance(raw, bytes):
                    self._last_tts_audio_at = asyncio.get_running_loop().time()
                    if not self._suppress_response:
                        await self.on_audio(self.role, raw)
                    continue
                message = json.loads(raw)
                if message.get("type") == "stt":
                    if not await self._handle_stt(message):
                        # Background speech is neither a user turn nor memory.
                        continue
                    prefetch = getattr(self.tools, "prefetch_context", None)
                    if callable(prefetch) and self.last_stt_text.strip():
                        asyncio.create_task(
                            prefetch(self.role, self.last_stt_text),
                            name=f"context-prefetch-{self.role.value}",
                        )
                await self._handle_conversation_event(message)
                if (
                    message.get("type") == "tts"
                    and message.get("state") in ("start", "sentence_start")
                    and self._suppress_response
                ):
                    # Do not let a rejected cloud reply put Shell into its
                    # speaking state after the synthetic stop above.
                    continue
                if message.get("type") == "mcp":
                    payload = message.get("payload") or {}
                    if payload.get("method") == "tools/call":
                        # Tool work can take minutes. Keep reading speech,
                        # interrupts and socket closure while it runs, but
                        # serialize side effects in their received order.
                        if len(self._tool_tasks) >= 16:
                            await self._send_mcp({
                                "jsonrpc": "2.0", "id": payload.get("id"),
                                "error": {"code": -32000, "message": "Tool queue is full; retry after pending calls finish"},
                            })
                        else:
                            task = asyncio.create_task(
                                self._run_tool_call(payload), name=f"tool-{self.role.value}"
                            )
                            self._tool_tasks.add(task)
                            task.add_done_callback(self._tool_tasks.discard)
                    else:
                        await self._handle_mcp(payload)
                await self.on_json(self.role, message)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            terminal_event_sent = True
            await self.on_json(
                self.role, {"type": "connection_error", "message": str(exc)}
            )
        finally:
            self.connection = None
            self.listening = False
            self.speaking = False
            tasks = list(self._tool_tasks)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            self._tool_tasks.clear()
            if not terminal_event_sent:
                try:
                    await self.on_json(
                        self.role,
                        {
                            "type": "connection_closed",
                            "message": "XiaoZhi session closed",
                        },
                    )
                except Exception:
                    pass

    async def _run_tool_call(self, payload: dict[str, Any]) -> None:
        try:
            async with self._tool_lock:
                await self._handle_mcp(payload)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A failed response write must not become an unobserved task
            # exception. The receive loop owns terminal socket notification.
            connection = self.connection
            if connection is not None:
                try:
                    await connection.close()
                except Exception:
                    pass

    async def _handle_stt(self, message: dict[str, Any]) -> bool:
        """Authorize a final transcript, or silently reopen listening.

        Returns False for background/non-addressed speech so callers do not
        publish it to conversation history or the memory curator.
        """
        self.stt_messages += 1
        raw_text = str(message.get("text") or "")
        self.last_stt_text = self._normalize_transcript(raw_text)
        normalize = getattr(self.tools, "normalize_transcript", None)
        applied: list[str] = []
        if callable(normalize) and self.last_stt_text:
            self.last_stt_text, applied = await normalize(self.role, self.last_stt_text)
        message["text"] = self.last_stt_text
        self.last_asr_language = str(message.get("language") or self._detect_language(self.last_stt_text))
        try:
            confidence = message.get("confidence")
            self.last_asr_confidence = float(confidence) if confidence is not None else None
        except (TypeError, ValueError):
            self.last_asr_confidence = None
        if self._listen_started_at:
            self.last_asr_latency_ms = round(
                (asyncio.get_running_loop().time() - self._listen_started_at) * 1000, 1
            )
        message["_ren_asr"] = {
            "provider": self.asr_provider,
            "language": self.last_asr_language,
            "confidence": self.last_asr_confidence,
            "latency_ms": self.last_asr_latency_ms,
            "normalized": self.last_stt_text != raw_text,
            "vocabulary_aliases": applied,
        }
        if not self.last_stt_text:
            # A cloud end-of-silence marker is not a user turn. Abort any
            # speculative response and reopen continuous listening quietly.
            self._suppress_response = True
            await self.interrupt_speaking("empty_transcript")
            return False
        if not self.wake_words:
            self._response_authorized = True
            self._suppress_response = False
            return True
        self._wake_authorized = self._wake_authorized or self._has_wake_word(self.last_stt_text)
        if self._wake_authorized:
            self._response_authorized = True
            self._suppress_response = False
            await self._record_speech_metric(True, self.last_stt_text != raw_text)
            return True
        self.ignored_stt_messages += 1
        self._response_authorized = False
        await self._record_speech_metric(False, self.last_stt_text != raw_text)
        self._suppress_response = True
        await self.interrupt_speaking("wake_word_not_detected")
        return False

    async def _record_speech_metric(self, accepted: bool, normalized: bool) -> None:
        recorder = getattr(self.tools, "record_speech_metric", None)
        if not callable(recorder) or self.role is not AgentRole.PRESENCE:
            return
        try:
            await recorder(self.role, {
                "accepted": accepted,
                "provider": self.asr_provider,
                "language": self.last_asr_language,
                "confidence": self.last_asr_confidence,
                "latency_ms": self.last_asr_latency_ms,
                "normalized": normalized,
                "wake_variant": self._local_wake_word or self._opening_wake_variant(self.last_stt_text),
            })
        except Exception:
            pass

    async def _handle_conversation_event(self, message: dict[str, Any]) -> None:
        if message.get("type") != "tts":
            return
        state = message.get("state")
        if state in ("start", "sentence_start"):
            if not self._response_authorized:
                # Continuous listening authorizes capture, not a reply. Some
                # cloud sessions emit a speculative farewell when silence ends;
                # require an accepted transcript (or trusted local text probe)
                # before any TTS is allowed to reach the user.
                already_suppressed = self._suppress_response
                self._suppress_response = True
                self.speaking = False
                if not already_suppressed:
                    await self.interrupt_speaking("no_user_turn")
                return
            if self.wake_words and not self._wake_authorized:
                self._suppress_response = True
                self.speaking = False
                await self.interrupt_speaking("wake_word_not_detected")
                return
            self.speaking = True
            now = asyncio.get_running_loop().time()
            self._speaking_started_at = now
            self._last_tts_audio_at = now
            # Realtime is only valid when the client has working AEC. Ren
            # currently advertises AEC=false, so auto mode pauses capture.
            self.listening = bool(
                not self._resume_after_response
                and self.continuous_listening
                and self.listening_mode == "realtime"
            )
        elif state == "stop":
            self.speaking = False
            self._suppress_response = False
            self._response_authorized = False
            self._wake_authorized = not self.wake_words
            self._local_wake_word = ""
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

    def _has_wake_word(self, text: str) -> bool:
        """Accept Ren (and configured ASR variants) only as an address.

        Limiting detection to the opening words avoids waking merely because a
        television or another person mentions Ren later in a sentence.
        """
        normalized = re.sub(r"[^\w\u0900-\u097f']+", " ", text.casefold()).strip()
        if not normalized:
            return False
        opening = normalized.split()[:4]
        fillers = {"hey", "hi", "hello", "okay", "ok", "please", "arre", "arey", "अरे"}
        addressed = [token for token in opening if token not in fillers]
        return bool(addressed and addressed[0] in self.wake_words)

    def _opening_wake_variant(self, text: str) -> str:
        normalized = re.sub(r"[^\w\u0900-\u097f']+", " ", text.casefold()).strip()
        fillers = {"hey", "hi", "hello", "okay", "ok", "please", "arre", "arey", "अरे"}
        for token in normalized.split()[:4]:
            if token not in fillers:
                return token if token in self.wake_words else ""
        return ""

    def _normalize_transcript(self, text: str) -> str:
        normalized = " ".join(text.strip().split())
        for source, target in self.transcript_replacements:
            normalized = re.sub(
                rf"(?<!\w){re.escape(source)}(?!\w)", target, normalized,
                flags=re.IGNORECASE,
            )
        words = normalized.split()
        variant = self._opening_wake_variant(normalized)
        if words and variant:
            for index, word in enumerate(words[:4]):
                token = re.sub(r"[^\w\u0900-\u097f']+", "", word.casefold())
                if token == variant:
                    words[index] = re.sub(
                        re.escape(variant), "Ren", word, count=1, flags=re.IGNORECASE
                    )
                    normalized = " ".join(words)
                    break
        return normalized

    @staticmethod
    def _detect_language(text: str) -> str:
        if re.search(r"[\u0900-\u097f]", text):
            return "hi-IN" if not re.search(r"[A-Za-z]", text) else "hi-IN+en-IN"
        return "en-IN"

    async def _handle_mcp(self, payload: dict[str, Any]) -> None:
        method = payload.get("method")
        request_id = payload.get("id")
        if request_id is None:
            return
        if payload.get("jsonrpc") != "2.0":
            await self._send_mcp({
                "jsonrpc": "2.0", "id": request_id,
                "error": {"code": -32600, "message": "Invalid JSON-RPC request"},
            })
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
                if self.role is AgentRole.PRESENCE and self.wake_words:
                    result["instructions"] = (
                        "The user enabled wake-word mode: respond only to turns "
                        "authorized by Ren's local wake gate. "
                        + ROLE_INSTRUCTIONS[self.role].replace(
                            "Respond to ordinary microphone conversation without requiring a wake word. ", ""
                        )
                    )
            elif method == "tools/list":
                params = payload.get("params") or {}
                if not isinstance(params, dict):
                    raise ValueError("tools/list params must be an object")
                result = self._paginate_tools(
                    await self.tools.list_tools(self.role),
                    str(params.get("cursor") or ""),
                )
            elif method == "tools/call":
                params = payload.get("params") or {}
                if not isinstance(params, dict):
                    raise ValueError("tools/call params must be an object")
                tool_name = params.get("name")
                arguments = params.get("arguments") or {}
                if not isinstance(tool_name, str) or not tool_name:
                    raise ValueError("tools/call requires a tool name")
                if not isinstance(arguments, dict):
                    raise ValueError("tools/call arguments must be an object")
                cache_key = json.dumps(
                    {"id": request_id, "name": tool_name, "arguments": arguments},
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                )
                cached = self._mcp_tool_cache.get(cache_key)
                if cached is not None:
                    self._mcp_tool_cache.move_to_end(cache_key)
                    await self._send_mcp(
                        {"jsonrpc": "2.0", "id": request_id, "result": cached}
                    )
                    return
                self.mcp_tool_calls += 1
                self.last_tool_name = tool_name
                result = await self.tools.call_tool(
                    self.role,
                    tool_name,
                    arguments,
                )
                self.last_tool_error = ""
                if result.get("isError"):
                    self.mcp_tool_failures += 1
                    content = result.get("content") or []
                    if content and isinstance(content[0], dict):
                        self.last_tool_error = str(content[0].get("text") or "")[:300]
                    detail = self.last_tool_error
                    try:
                        decoded = json.loads(detail)
                        if isinstance(decoded, dict) and decoded.get("error"):
                            detail = str(decoded["error"])
                    except (TypeError, ValueError):
                        pass
                    self.last_tool_error = detail[:300]
                    protocol_code = None
                    if detail.startswith("Invalid arguments for "):
                        protocol_code = -32602
                    elif detail.startswith("Tool is unavailable to "):
                        protocol_code = -32601
                    if protocol_code is not None:
                        await self._send_mcp({
                            "jsonrpc": "2.0",
                            "id": request_id,
                            "error": {"code": protocol_code, "message": detail},
                        })
                        return
                self._mcp_tool_cache[cache_key] = result
                self._mcp_tool_cache.move_to_end(cache_key)
                while len(self._mcp_tool_cache) > 128:
                    self._mcp_tool_cache.popitem(last=False)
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
        except ValueError as exc:
            self.mcp_tool_failures += 1
            self.last_tool_error = str(exc)[:300]
            await self._send_mcp(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32602, "message": str(exc)},
                }
            )
        except Exception as exc:
            self.mcp_tool_failures += 1
            self.last_tool_error = str(exc)[:300]
            await self._send_mcp(
                {
                    "jsonrpc": "2.0",
                    "id": request_id,
                    "error": {"code": -32000, "message": str(exc)},
                }
            )

    @staticmethod
    def _paginate_tools(
        tools: list[dict[str, Any]], cursor: str, *, max_payload_bytes: int = 7200
    ) -> dict[str, Any]:
        """Build XiaoZhi-compatible MCP pages below its 8 KB payload ceiling."""

        start = 0
        if cursor:
            matches = [
                index for index, tool in enumerate(tools)
                if str(tool.get("name") or "") == cursor
            ]
            if not matches:
                raise ValueError("Unknown tools/list cursor")
            start = matches[0]
        page: list[dict[str, Any]] = []
        next_cursor = ""
        for index in range(start, len(tools)):
            candidate = page + [tools[index]]
            body = {"tools": candidate}
            encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
            if page and len(encoded.encode("utf-8")) > max_payload_bytes:
                next_cursor = str(tools[index].get("name") or "")
                break
            page = candidate
        result: dict[str, Any] = {"tools": page}
        if next_cursor:
            result["nextCursor"] = next_cursor
        return result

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
