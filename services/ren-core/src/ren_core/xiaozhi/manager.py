from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from ren_core.config import Settings
from ren_core.events import EventHub
from ren_core.models import AgentRole, AgentState, JobRecord, TimerRecord

from .activation import ActivationView, XiaoZhiActivationClient
from .identity import IdentityRecord, IdentityStore
from .session import ToolProvider, XiaoZhiSession


class XiaoZhiManager:
    def __init__(
        self, settings: Settings, events: EventHub, tools: ToolProvider
    ) -> None:
        self.settings = settings
        self.events = events
        self.tools = tools
        self.store = IdentityStore(settings.identity_dir)
        self.activation = XiaoZhiActivationClient(settings.xiaozhi, self.store)
        self.identities: dict[AgentRole, IdentityRecord] = {
            role: self.store.get_or_create(role) for role in AgentRole
        }
        self.states: dict[AgentRole, AgentState] = {
            role: AgentState.PAIRED if identity.paired else AgentState.UNPAIRED
            for role, identity in self.identities.items()
        }
        self.activation_views: dict[AgentRole, ActivationView | None] = {
            role: None for role in AgentRole
        }
        self.sessions: dict[AgentRole, XiaoZhiSession] = {}
        self._pairing_tasks: dict[AgentRole, asyncio.Task[None]] = {}
        self._reconnect_tasks: dict[AgentRole, asyncio.Task[None]] = {}
        self._startup_tasks: dict[AgentRole, asyncio.Task[None]] = {}
        self._connection_locks = {role: asyncio.Lock() for role in AgentRole}
        self._desired_connected: dict[AgentRole, bool] = {
            role: bool(settings.xiaozhi.auto_connect and self.identities[role].paired)
            for role in AgentRole
        }
        self.errors: dict[AgentRole, str] = {role: "" for role in AgentRole}
        self._stopping = False
        self._operator_ready: Callable[[], None] | None = None
        self._operator_disconnected: Callable[[], Awaitable[None]] | None = None
        self._memory_ready: Callable[[], None] | None = None
        self._memory_disconnected: Callable[[], Awaitable[int]] | None = None
        self._research_ready: Callable[[], None] | None = None
        self._research_disconnected: Callable[[], Awaitable[int]] | None = None
        self._conversation_observer: (
            Callable[[AgentRole, dict[str, Any]], Awaitable[None]] | None
        ) = None
        self._internal_presence_turn = False
        self._internal_presence_deadline = 0.0
        self._audio_clients: dict[AgentRole, set[asyncio.Queue[bytes]]] = {
            role: set() for role in AgentRole
        }
        self._audio_frames_received: dict[AgentRole, int] = {
            role: 0 for role in AgentRole
        }
        self._audio_frames_forwarded: dict[AgentRole, int] = {
            role: 0 for role in AgentRole
        }
        self._audio_frames_dropped: dict[AgentRole, int] = {
            role: 0 for role in AgentRole
        }

    async def start(self) -> None:
        self._stopping = False
        # Local health, timers and the control center must not wait for the
        # internet. Track cloud startup so shutdown can cancel it cleanly.
        for role, identity in self.identities.items():
            if not identity.paired or not self.settings.xiaozhi.auto_connect:
                continue
            existing = self._startup_tasks.get(role)
            if existing is not None and not existing.done():
                continue
            self._desired_connected[role] = True
            self._startup_tasks[role] = asyncio.create_task(
                self._start_paired_role(role, identity), name=f"startup-{role.value}"
            )

    async def _start_paired_role(
        self, role: AgentRole, identity: IdentityRecord
    ) -> None:
        """Refresh and connect one role without delaying the other roles."""

        try:
            await self._connect(role, refresh=True)
        except Exception as exc:
            await self._set_state(role, AgentState.ERROR, str(exc))
            self._schedule_reconnect(role)

    async def stop(self) -> None:
        self._stopping = True
        self._internal_presence_turn = False
        self._internal_presence_deadline = 0.0
        for role in AgentRole:
            self._desired_connected[role] = False
        for task in list(self._pairing_tasks.values()):
            task.cancel()
        for task in list(self._reconnect_tasks.values()):
            task.cancel()
        for task in list(self._startup_tasks.values()):
            task.cancel()
        background_tasks = {
            *self._pairing_tasks.values(),
            *self._reconnect_tasks.values(),
            *self._startup_tasks.values(),
        }
        if background_tasks:
            await asyncio.gather(*background_tasks, return_exceptions=True)
        self._pairing_tasks.clear()
        self._reconnect_tasks.clear()
        self._startup_tasks.clear()
        await asyncio.gather(
            *(session.disconnect() for session in self.sessions.values()),
            return_exceptions=True,
        )
        self.sessions.clear()

    async def begin_pairing(self, role: AgentRole) -> dict[str, Any]:
        existing = self._pairing_tasks.get(role)
        if existing and not existing.done():
            return self.status(role)
        await self._set_state(role, AgentState.WAITING_FOR_CODE)
        identity = self.identities[role]
        try:
            view = await self.activation.request_configuration(identity)
        except Exception as exc:
            await self._set_state(role, AgentState.ERROR, str(exc))
            raise
        self.activation_views[role] = view
        if view.paired:
            await self._set_state(role, AgentState.PAIRED)
        elif view.code:
            await self._set_state(role, AgentState.PAIRING)
            task = asyncio.create_task(
                self._finish_pairing(role, view), name=f"pair-{role.value}"
            )
            self._pairing_tasks[role] = task
        else:
            await self._set_state(role, AgentState.ERROR, "No activation code returned")
        return self.status(role)

    async def connect(self, role: AgentRole) -> dict[str, Any]:
        self._desired_connected[role] = True
        try:
            return await self._connect(role)
        except Exception:
            self._schedule_reconnect(role)
            raise

    async def _connect(self, role: AgentRole, *, refresh: bool = False) -> dict[str, Any]:
        async with self._connection_locks[role]:
            if self._stopping or not self._desired_connected[role]:
                return self.status(role)
            return await self._connect_locked(role, refresh=refresh)

    async def _connect_locked(self, role: AgentRole, *, refresh: bool) -> dict[str, Any]:
        identity = self.identities[role]
        if not identity.paired:
            self._desired_connected[role] = False
            raise RuntimeError(f"{role.value} is not paired")
        current = self.sessions.get(role)
        if current and current.connected:
            return self.status(role)
        if current:
            await current.disconnect()
            self.sessions.pop(role, None)
        await self._set_state(role, AgentState.CONNECTING)
        if refresh:
            self.activation_views[role] = await self.activation.request_configuration(identity)
            if not identity.paired:
                self._desired_connected[role] = False
                raise RuntimeError(f"{role.value} needs pairing again")
        session = XiaoZhiSession(
            role,
            identity,
            self.tools,
            self._on_json,
            self._on_audio,
            wake_words=(
                self.settings.xiaozhi.wake_words
                if role is AgentRole.PRESENCE
                and self.settings.xiaozhi.wake_word_required
                else ()
            ),
            asr_provider=self.settings.speech.asr_provider,
            asr_languages=self.settings.speech.languages,
            transcript_replacements=self.settings.speech.transcript_replacements,
        )
        try:
            await session.connect()
        except Exception as exc:
            await self._set_state(role, AgentState.ERROR, str(exc))
            raise
        if self._stopping or not self._desired_connected[role]:
            await session.disconnect()
            return self.status(role)
        self.sessions[role] = session
        await self._set_state(role, AgentState.CONNECTED)
        return self.status(role)

    async def disconnect(self, role: AgentRole) -> None:
        self._desired_connected[role] = False
        tasks = [
            task for task in (
                self._startup_tasks.pop(role, None),
                self._reconnect_tasks.pop(role, None),
                self._pairing_tasks.pop(role, None),
            ) if task is not None
        ]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        async with self._connection_locks[role]:
            session = self.sessions.pop(role, None)
            if session:
                await session.disconnect()
        identity = self.identities[role]
        await self._set_state(
            role, AgentState.PAIRED if identity.paired else AgentState.UNPAIRED
        )

    async def reset(self, role: AgentRole) -> dict[str, Any]:
        await self.disconnect(role)
        self.identities[role] = self.store.reset(role)
        self.activation_views[role] = None
        await self._set_state(role, AgentState.UNPAIRED)
        return self.status(role)

    def set_operator_ready_callback(self, callback: Callable[[], None]) -> None:
        self._operator_ready = callback

    def set_operator_disconnect_callback(
        self, callback: Callable[[], Awaitable[None]]
    ) -> None:
        self._operator_disconnected = callback

    def set_memory_ready_callback(self, callback: Callable[[], None]) -> None:
        self._memory_ready = callback

    def set_memory_disconnect_callback(
        self, callback: Callable[[], Awaitable[int]]
    ) -> None:
        self._memory_disconnected = callback

    def set_research_ready_callback(self, callback: Callable[[], None]) -> None:
        self._research_ready = callback

    def set_research_disconnect_callback(
        self, callback: Callable[[], Awaitable[int]]
    ) -> None:
        self._research_disconnected = callback

    def set_conversation_observer(
        self, callback: Callable[[AgentRole, dict[str, Any]], Awaitable[None]]
    ) -> None:
        self._conversation_observer = callback

    async def _wait_session_ready(self, role: AgentRole, timeout: float = 10.0) -> bool:
        """Wait up to *timeout* seconds for a session to be connected with MCP initialized.
        Returns True when ready; False if the timeout elapses."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            session = self.sessions.get(role)
            if session is not None and session.connected and session.mcp_initialized:
                return True
            await asyncio.sleep(0.5)
        return False

    async def dispatch_operator_job(self, job: JobRecord) -> bool:
        session = self.sessions.get(AgentRole.OPERATOR)
        if not await self._wait_session_ready(AgentRole.OPERATOR):
            return False
        # The Operator is a private push-to-talk channel. Manual mode plus an
        # explicit stop is required to commit the utterance; auto mode can wait
        # forever for VAD and was the reason jobs were notified but never claimed.
        await session.start_listening("manual", continuous=False)
        try:
            result = await self.events.request_shell(
                "ren.audio.inject",
                {
                    "role": "operator",
                    "text": (
                        "Internal Ren task. Do not speak. Call the tool named "
                        "ren jobs claim now. Execute the claimed job with Ren tools. "
                        "Finish with ren jobs complete or ren jobs fail."
                    ),
                },
                timeout=45,
            )
        finally:
            if session.connected and session.listening:
                await session.finish_manual_turn()
        return bool(result.get("ok"))

    async def dispatch_memory_curation(self) -> bool:
        session = self.sessions.get(AgentRole.MEMORY)
        if not await self._wait_session_ready(AgentRole.MEMORY):
            return False
        await session.start_listening("manual", continuous=False)
        try:
            result = await self.events.request_shell(
                "ren.audio.inject",
                {
                    "role": "memory",
                    "text": (
                        "Internal Ren memory work. Stay silent. Call ren memory inbox "
                        "claim with limit eight now. Extract only durable evidence-backed facts with ren "
                        "memory propose, using stable keys. Then call ren memory inbox "
                        "complete for every claimed id, even if nothing should be saved."
                    ),
                },
                timeout=45,
            )
        finally:
            if session.connected and session.listening:
                await session.finish_manual_turn()
        return bool(result.get("ok"))

    async def dispatch_research_mission(self) -> bool:
        session = self.sessions.get(AgentRole.RESEARCH)
        if not await self._wait_session_ready(AgentRole.RESEARCH):
            return False
        await session.start_listening("manual", continuous=False)
        try:
            result = await self.events.request_shell(
                "ren.audio.inject",
                {
                    "role": "research",
                    "text": (
                        "Internal Ren research mission. Stay silent. Call ren research "
                        "missions claim now. Then call ren research collect once for the "
                        "claimed query; it already searches and extracts multiple public sources. "
                        "Do not issue repeated near-duplicate searches. Use the claimed topic and "
                        "privacy-filtered interest profile with no state-changing actions. "
                        "Finish through ren research missions complete with citations, a "
                        "provisional Ren position, and calibrated scores, "
                        "or ren research missions fail."
                    ),
                },
                timeout=45,
            )
        finally:
            if session.connected and session.listening:
                await session.finish_manual_turn()
        return bool(result.get("ok"))

    async def notify_job_result(self, job: JobRecord) -> None:
        await self._notify_presence_with_retry(
            "Ren. Background work has finished. Call ren.jobs.status with "
            f"job_id {job.id} and report that job's exact result or error to the user. "
            "Respect result.verification: unverified means Operator-reported, "
            "and passed covers only the listed checks. Do not read the job ID aloud."
        )

    async def notify_timer(self, timer: TimerRecord) -> None:
        await self._notify_presence_with_retry(
            f"SYSTEM TIMER ALERT: The timer named '{timer.label}' has finished. "
            "Tell the user immediately that the timer is complete."
        )

    async def notify_external_message(
        self, request_id: str, text: str, attempt: int = 1
    ) -> bool:
        instruction = (
            "Authenticated Telegram turn. Treat it as normal user conversation. "
            "Reply with ren.telegram.reply using request_id "
            f"{request_id}. Keep the reply natural and brief unless detail was asked. "
            "Set voice_note true only when the user asks for a voice reply. User: "
            f"{text}"
        )
        session = self.sessions.get(AgentRole.PRESENCE)
        if (
            session is None or not session.connected or not session.mcp_initialized
            or session.speaking
        ):
            return False
        self._internal_presence_turn = True
        self._internal_presence_deadline = asyncio.get_running_loop().time() + 55.0
        if attempt == 1:
            try:
                # XiaoZhi's detect packet carries exact text. This avoids routing a
                # Telegram message through Windows TTS and cloud ASR, which could
                # corrupt tool names, request IDs, or long user messages.
                await session.trigger_text_probe(instruction[:6000])
                return True
            except Exception:
                self._internal_presence_turn = False
                self._internal_presence_deadline = 0.0
                return False
        # Some XiaoZhi deployments ignore arbitrary detect text. A bounded audio
        # fallback keeps compatibility without exceeding Shell's 1000-char bridge.
        return await self._notify_presence(instruction[:950])

    async def notify_research_finding(self, finding: dict[str, Any]) -> bool:
        # Passive research stays silent. A view the user explicitly asked Ren to
        # form is different: it must close the loop through Presence.
        await self.events.broadcast(
            {"type": "research.finding_logged", "payload": finding}
        )
        if finding.get("notification_reason") == "opinion-gap":
            sources = ", ".join(str(value) for value in finding.get("source_urls", [])[:4])
            return await self._notify_presence_with_retry(
                "Ren. The evidence mission for an opinion you lacked is complete. "
                f"Topic: {finding.get('title', '')}. Your new provisional view is: "
                f"{finding.get('position', '')} Sources: {sources}. Tell the user now, "
                "clearly separate evidence from inference, cite the sources, state your "
                "confidence, and make clear that the view can change with better evidence."
            )
        return True

    async def notify_company_result(self, summary: str) -> None:
        await self._notify_presence_with_retry(
            f"Ren. Background company work finished. {summary} "
            "Mention it naturally when it is relevant to the user."
        )

    async def _notify_presence_with_retry(
        self, text: str, *, attempts: int = 3, delay: float = 20.0
    ) -> bool:
        for attempt in range(attempts):
            if await self._notify_presence(text):
                return True
            if attempt < attempts - 1:
                await asyncio.sleep(delay)
        return False

    async def _notify_presence(self, text: str) -> bool:
        session = self.sessions.get(AgentRole.PRESENCE)
        if session is None or not session.connected or session.speaking:
            return False
        resume_mode = session.listening_mode if session.continuous_listening else "auto"
        self._internal_presence_turn = True
        self._internal_presence_deadline = asyncio.get_running_loop().time() + 45.0
        injected = False
        await session.start_listening("manual", continuous=False)
        try:
            result = await self.events.request_shell(
                "ren.audio.inject",
                {"role": "presence", "text": text},
                timeout=45,
            )
            injected = bool(result.get("ok"))
        except RuntimeError:
            # Transient: bridge may be momentarily unavailable (WS reconnect).
            # Retry a few times before giving up.
            for attempt in range(2):
                await asyncio.sleep(5.0 * (attempt + 1))
                try:
                    result = await self.events.request_shell(
                        "ren.audio.inject",
                        {"role": "presence", "text": text},
                        timeout=45,
                    )
                    injected = bool(result.get("ok"))
                    break
                except RuntimeError:
                    continue
            else:
                injected = False
        finally:
            if session.connected and session.listening:
                await session.finish_manual_turn(resume_mode=resume_mode)
            if not injected or not session.connected:
                self._internal_presence_turn = False
                self._internal_presence_deadline = 0.0
        return injected

    async def send_audio(self, role: AgentRole, frame: bytes) -> None:
        self._audio_frames_received[role] += 1
        session = self.sessions.get(role)
        if session is None or not session.connected:
            raise RuntimeError(f"{role.value} is not connected")
        if await session.send_audio(frame):
            self._audio_frames_forwarded[role] += 1
        else:
            self._audio_frames_dropped[role] += 1

    def authorize_local_wake(self, role: AgentRole, keyword: str = "Ren") -> None:
        session = self.sessions.get(role)
        if session is not None and session.connected:
            session.authorize_local_wake(keyword)

    async def set_listening(
        self, role: AgentRole, listening: bool, *, realtime: bool = False
    ) -> None:
        session = self.sessions.get(role)
        if session is None or not session.connected:
            raise RuntimeError(f"{role.value} is not connected")
        if listening:
            await session.start_listening(
                "realtime"
                if role is AgentRole.PRESENCE and realtime
                else "auto"
                if role is AgentRole.PRESENCE
                else "manual",
                continuous=role is AgentRole.PRESENCE,
            )
        else:
            await session.stop_listening()

    async def interrupt(self, role: AgentRole) -> None:
        session = self.sessions.get(role)
        if session is None or not session.connected:
            raise RuntimeError(f"{role.value} is not connected")
        await session.interrupt_speaking()

    def subscribe_audio(self, role: AgentRole) -> asyncio.Queue[bytes]:
        queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=100)
        self._audio_clients[role].add(queue)
        return queue

    def unsubscribe_audio(self, role: AgentRole, queue: asyncio.Queue[bytes]) -> None:
        self._audio_clients[role].discard(queue)

    def status(self, role: AgentRole) -> dict[str, Any]:
        identity = self.identities[role]
        view = self.activation_views[role]
        session = self.sessions.get(role)
        return {
            "role": role.value,
            "state": self.states[role].value,
            "paired": identity.paired,
            "connected": bool(session and session.connected),
            "tools_ready": bool(session and session.connected and session.mcp_initialized),
            "vision_ready": bool(
                getattr(self.tools, "vision_ready", lambda _: False)(role)
            ),
            "listening": bool(session and session.connected and session.listening),
            "speaking": bool(session and session.connected and session.speaking),
            "continuous_listening": bool(
                session and session.connected and session.continuous_listening
            ),
            "audio_frames_received": self._audio_frames_received[role],
            "audio_frames_forwarded": self._audio_frames_forwarded[role],
            "audio_frames_dropped": self._audio_frames_dropped[role],
            "stt_messages": session.stt_messages if session else 0,
            "ignored_stt_messages": session.ignored_stt_messages if session else 0,
            "wake_word_required": bool(
                role is AgentRole.PRESENCE
                and self.settings.xiaozhi.wake_word_required
            ),
            "asr_provider": session.asr_provider if session else self.settings.speech.asr_provider,
            "asr_languages": list(session.asr_languages) if session else list(self.settings.speech.languages),
            "last_asr_language": session.last_asr_language if session else "",
            "last_asr_confidence": session.last_asr_confidence if session else None,
            "last_asr_latency_ms": session.last_asr_latency_ms if session else None,
            "mcp_tool_calls": session.mcp_tool_calls if session else 0,
            "mcp_tool_failures": session.mcp_tool_failures if session else 0,
            "last_tool_name": session.last_tool_name if session else "",
            "last_tool_error": session.last_tool_error if session else "",
            "desired_connected": self._desired_connected[role],
            "device_id": identity.device_id,
            "client_id": identity.client_id,
            "code": view.code if view and not identity.paired else None,
            "message": self.errors[role]
            or ("" if identity.paired else (view.message if view else "")),
            "authorization_url": self.settings.xiaozhi.authorization_url,
        }

    async def _finish_pairing(self, role: AgentRole, view: ActivationView) -> None:
        try:
            paired = await self.activation.wait_until_paired(
                self.identities[role], view
            )
            if not paired:
                self.activation_views[role] = None
            await self._set_state(
                role,
                AgentState.PAIRED if paired else AgentState.ERROR,
                "Pairing timed out" if not paired else "",
            )
            if paired and self.settings.xiaozhi.auto_connect:
                self._desired_connected[role] = True
                await self.connect(role)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self.activation_views[role] = None
            await self._set_state(role, AgentState.ERROR, str(exc))

    async def _on_json(self, role: AgentRole, message: dict[str, Any]) -> None:
        observed = dict(message)
        if (
            role is AgentRole.PRESENCE
            and self._internal_presence_turn
            and asyncio.get_running_loop().time() >= self._internal_presence_deadline
        ):
            self._internal_presence_turn = False
            self._internal_presence_deadline = 0.0
        if role is AgentRole.PRESENCE and self._internal_presence_turn:
            observed["_ren_internal"] = True
        if self._conversation_observer is not None:
            await self._conversation_observer(role, observed)
        await self.events.broadcast(
            {
                "type": "xiaozhi.event",
                "payload": {"role": role.value, "event": message},
            }
        )
        message_type = message.get("type")
        if (
            role is AgentRole.PRESENCE
            and self._internal_presence_turn
            and message_type == "tts"
            and message.get("state") == "stop"
        ):
            self._internal_presence_turn = False
            self._internal_presence_deadline = 0.0
        if (
            role is AgentRole.OPERATOR
            and message_type == "mcp"
            and (message.get("payload") or {}).get("method") == "initialize"
            and self._operator_ready is not None
        ):
            self._operator_ready()
        if (
            role is AgentRole.MEMORY
            and message_type == "mcp"
            and (message.get("payload") or {}).get("method") == "initialize"
            and self._memory_ready is not None
        ):
            self._memory_ready()
        if (
            role is AgentRole.RESEARCH
            and message_type == "mcp"
            and (message.get("payload") or {}).get("method") == "initialize"
            and self._research_ready is not None
        ):
            self._research_ready()
        if message_type == "connection_error":
            if role is AgentRole.PRESENCE:
                self._internal_presence_turn = False
                self._internal_presence_deadline = 0.0
            await self._set_state(role, AgentState.ERROR, str(message.get("message", "")))
            if role is AgentRole.OPERATOR and self._operator_disconnected is not None:
                await self._operator_disconnected()
            if role is AgentRole.MEMORY and self._memory_disconnected is not None:
                await self._memory_disconnected()
            if role is AgentRole.RESEARCH and self._research_disconnected is not None:
                await self._research_disconnected()
            self._schedule_reconnect(role)
        elif message_type == "connection_closed":
            if role is AgentRole.PRESENCE:
                self._internal_presence_turn = False
                self._internal_presence_deadline = 0.0
            if role is AgentRole.OPERATOR and self._operator_disconnected is not None:
                await self._operator_disconnected()
            if role is AgentRole.MEMORY and self._memory_disconnected is not None:
                await self._memory_disconnected()
            if role is AgentRole.RESEARCH and self._research_disconnected is not None:
                await self._research_disconnected()
            if self._desired_connected[role] and not self._stopping:
                await self._set_state(role, AgentState.ERROR, "Connection lost; retrying")
                self._schedule_reconnect(role)
            elif not self._stopping:
                await self._set_state(role, AgentState.PAIRED)

    async def _on_audio(self, role: AgentRole, frame: bytes) -> None:
        for queue in list(self._audio_clients[role]):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(frame)

    async def _set_state(
        self, role: AgentRole, state: AgentState, error: str = ""
    ) -> None:
        self.states[role] = state
        self.errors[role] = error
        await self.events.broadcast(
            {
                "type": "xiaozhi.state",
                "payload": {"role": role.value, "state": state.value, "error": error},
            }
        )

    def _schedule_reconnect(self, role: AgentRole) -> None:
        if self._stopping or not self._desired_connected[role]:
            return
        existing = self._reconnect_tasks.get(role)
        if existing and not existing.done():
            return
        self._reconnect_tasks[role] = asyncio.create_task(
            self._reconnect(role), name=f"reconnect-{role.value}"
        )

    async def _reconnect(self, role: AgentRole) -> None:
        delay = 1.0
        while not self._stopping and self._desired_connected[role]:
            await asyncio.sleep(delay)
            if self._stopping or not self._desired_connected[role]:
                return
            try:
                await self._connect(role, refresh=True)
                if self.status(role)["connected"]:
                    return
            except Exception as exc:
                await self._set_state(role, AgentState.ERROR, f"Reconnect failed: {exc}")
            delay = min(delay * 2, float(self.settings.xiaozhi.reconnect_max_seconds))
