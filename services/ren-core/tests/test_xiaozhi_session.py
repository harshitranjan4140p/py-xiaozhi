import asyncio
import json
from typing import Any

import pytest

from ren_core.config import PermissionSettings
from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.jobs import JobDirector
from ren_core.memory import MemoryStore
from ren_core.models import AgentRole, JobRecord
from ren_core.permissions import PermissionEngine
from ren_core.timers import TimerService
from ren_core.tools import RenToolRouter
from ren_core.xiaozhi.identity import IdentityRecord
from ren_core.xiaozhi.manager import XiaoZhiManager
from ren_core.xiaozhi.session import XiaoZhiSession


class FakeConnection:
    def __init__(self) -> None:
        self.sent: list[str | bytes] = []

    async def send(self, payload: str | bytes) -> None:
        self.sent.append(payload)


@pytest.mark.asyncio
async def test_failed_handshake_closes_connection_and_allows_retry(monkeypatch: Any) -> None:
    identity = IdentityRecord(
        role=AgentRole.PRESENCE,
        device_id="02:00:00:00:00:01",
        client_id="test-client",
        serial_number="SN-TEST",
        hmac_key="test-key",
        websocket_url="wss://example.invalid/ws",
        websocket_token="token",
    )

    class BadHandshakeConnection(FakeConnection):
        closed = False

        async def recv(self) -> str:
            return '{"type":"error"}'

        async def close(self) -> None:
            self.closed = True

    connection = BadHandshakeConnection()

    async def connect(*args: Any, **kwargs: Any) -> BadHandshakeConnection:
        return connection

    monkeypatch.setattr("ren_core.xiaozhi.session.websockets.connect", connect)
    session = XiaoZhiSession(
        AgentRole.PRESENCE, identity, FakeTools(), ignore_json, ignore_audio
    )

    with pytest.raises(RuntimeError, match="Unexpected XiaoZhi handshake"):
        await session.connect()

    assert connection.closed is True
    assert session.connected is False
    assert session.session_id == ""


@pytest.mark.asyncio
async def test_receive_failure_emits_one_terminal_event() -> None:
    class FailingConnection(FakeConnection):
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise RuntimeError("socket reset")

    identity = IdentityRecord(
        role=AgentRole.OPERATOR,
        device_id="02:00:00:00:00:02",
        client_id="test-operator",
        serial_number="SN-OPERATOR",
        hmac_key="test-key",
    )
    events: list[dict[str, Any]] = []

    async def capture(role: AgentRole, message: dict[str, Any]) -> None:
        events.append(message)

    session = XiaoZhiSession(
        AgentRole.OPERATOR, identity, FakeTools(), capture, ignore_audio
    )
    session.connection = FailingConnection()  # type: ignore[assignment]

    await session._receive_loop()

    assert [event["type"] for event in events] == ["connection_error"]


@pytest.mark.asyncio
async def test_receive_loop_does_not_publish_unsolicited_tts_start() -> None:
    class OneMessageConnection(FakeConnection):
        def __init__(self) -> None:
            super().__init__()
            self._messages = iter(['{"type":"tts","state":"start"}'])

        def __aiter__(self):
            return self

        async def __anext__(self) -> str:
            try:
                return next(self._messages)
            except StopIteration:
                raise StopAsyncIteration

    events: list[dict[str, Any]] = []

    async def capture(role: AgentRole, message: dict[str, Any]) -> None:
        events.append(message)

    session, _ = make_session()
    connection = OneMessageConnection()
    session.connection = connection  # type: ignore[assignment]
    session.on_json = capture
    session.continuous_listening = True
    session.listening = True

    await session._receive_loop()

    assert not any(
        event.get("type") == "tts" and event.get("state") == "start"
        for event in events
    )
    assert events[0] == {
        "type": "tts",
        "state": "stop",
        "reason": "no_user_turn",
        "_interrupted": True,
    }


@pytest.mark.asyncio
async def test_manager_stop_awaits_and_clears_background_tasks() -> None:
    manager = object.__new__(XiaoZhiManager)
    manager._stopping = False
    manager._internal_presence_turn = True
    manager._internal_presence_deadline = 10.0
    manager._desired_connected = {role: True for role in AgentRole}
    pairing = asyncio.create_task(asyncio.sleep(30))
    reconnect = asyncio.create_task(asyncio.sleep(30))
    manager._pairing_tasks = {AgentRole.PRESENCE: pairing}
    manager._reconnect_tasks = {AgentRole.OPERATOR: reconnect}
    startup = asyncio.create_task(asyncio.sleep(30))
    manager._startup_tasks = {AgentRole.MEMORY: startup}
    manager.sessions = {}

    await manager.stop()

    assert pairing.cancelled()
    assert reconnect.cancelled()
    assert startup.cancelled()
    assert manager._pairing_tasks == {}
    assert manager._reconnect_tasks == {}


class FakeTools:
    async def configure_capabilities(self, role: AgentRole, capabilities: dict[str, Any]) -> None:
        pass

    async def list_tools(self, role: AgentRole) -> list[dict[str, Any]]:
        return []

    async def call_tool(
        self, role: AgentRole, name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        return {}


class PagingTools(FakeTools):
    def __init__(self) -> None:
        self.calls = 0

    async def list_tools(self, role: AgentRole) -> list[dict[str, Any]]:
        return [
            {
                "name": f"ren.test.tool_{index:02d}",
                "description": "x" * 420,
                "inputSchema": {
                    "type": "object",
                    "properties": {"value": {"type": "string"}},
                    "additionalProperties": False,
                },
            }
            for index in range(40)
        ]

    async def call_tool(
        self, role: AgentRole, name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls += 1
        return {"content": [{"type": "text", "text": "done"}], "isError": False}


async def ignore_json(role: AgentRole, message: dict[str, Any]) -> None:
    pass


async def ignore_audio(role: AgentRole, frame: bytes) -> None:
    pass


def make_session(
    *, wake_words: tuple[str, ...] = ()
) -> tuple[XiaoZhiSession, FakeConnection]:
    identity = IdentityRecord(
        role=AgentRole.PRESENCE,
        device_id="02:00:00:00:00:01",
        client_id="test-client",
        serial_number="SN-TEST",
        hmac_key="test-key",
    )
    session = XiaoZhiSession(
        AgentRole.PRESENCE,
        identity,
        FakeTools(),
        ignore_json,
        ignore_audio,
        wake_words=wake_words,
    )
    connection = FakeConnection()
    session.connection = connection  # type: ignore[assignment]
    session.session_id = "test-session"
    return session, connection


@pytest.mark.asyncio
async def test_mcp_tool_listing_is_paginated_below_xiaozhi_payload_limit() -> None:
    session, connection = make_session()
    session.tools = PagingTools()
    cursor = ""
    names: list[str] = []
    request_id = 1
    while True:
        await session._handle_mcp({
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/list",
            "params": {"cursor": cursor},
        })
        encoded = str(connection.sent[-1])
        assert len(encoded.encode("utf-8")) < 8000
        result = json.loads(encoded)["payload"]["result"]
        names.extend(tool["name"] for tool in result["tools"])
        cursor = str(result.get("nextCursor") or "")
        request_id += 1
        if not cursor:
            break
    assert names == [f"ren.test.tool_{index:02d}" for index in range(40)]


@pytest.mark.asyncio
async def test_duplicate_mcp_request_id_does_not_repeat_side_effect() -> None:
    session, connection = make_session()
    tools = PagingTools()
    session.tools = tools
    request = {
        "jsonrpc": "2.0",
        "id": 77,
        "method": "tools/call",
        "params": {"name": "ren.test.tool_00", "arguments": {"value": "same"}},
    }
    await session._handle_mcp(request)
    await session._handle_mcp(request)
    assert tools.calls == 1
    assert connection.sent[-1] == connection.sent[-2]


@pytest.mark.asyncio
async def test_invalid_mcp_arguments_return_json_rpc_error() -> None:
    session, connection = make_session()
    await session._handle_mcp({
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "ren.test", "arguments": "not-an-object"},
    })
    response = json.loads(str(connection.sent[-1]))["payload"]
    assert response["error"]["code"] == -32602
    assert session.mcp_tool_failures == 1


@pytest.mark.asyncio
async def test_real_router_works_end_to_end_through_mcp(tmp_path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = EventHub()
    router = RenToolRouter(
        JobDirector(database, events),
        MemoryStore(database),
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings()),
        tmp_path / "browser-profile",
    )
    identity = IdentityRecord(
        role=AgentRole.PRESENCE,
        device_id="02:00:00:00:00:11",
        client_id="integration-client",
        serial_number="SN-INTEGRATION",
        hmac_key="test-key",
    )
    session = XiaoZhiSession(
        AgentRole.PRESENCE, identity, router, ignore_json, ignore_audio
    )
    connection = FakeConnection()
    session.connection = connection  # type: ignore[assignment]
    session.session_id = "integration-session"

    await session._handle_mcp({
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {"capabilities": {}},
    })
    initialized = json.loads(str(connection.sent[-1]))["payload"]
    assert initialized["result"]["capabilities"] == {"tools": {}}
    assert session.mcp_initialized is True

    cursor = ""
    advertised: list[str] = []
    request_id = 2
    while True:
        await session._handle_mcp({
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/list",
            "params": {"cursor": cursor},
        })
        encoded = str(connection.sent[-1])
        assert len(encoded.encode("utf-8")) < 8000
        page = json.loads(encoded)["payload"]["result"]
        advertised.extend(tool["name"] for tool in page["tools"])
        cursor = str(page.get("nextCursor") or "")
        request_id += 1
        if not cursor:
            break
    assert advertised == [
        tool["name"] for tool in await router.list_tools(AgentRole.PRESENCE)
    ]
    assert "ren.mcp.health" in advertised

    time_request = {
        "jsonrpc": "2.0",
        "id": 100,
        "method": "tools/call",
        "params": {"name": "ren.time.now", "arguments": {}},
    }
    await session._handle_mcp(time_request)
    first_time_response = connection.sent[-1]
    await session._handle_mcp(time_request)
    assert connection.sent[-1] == first_time_response
    assert session.mcp_tool_calls == 1

    await session._handle_mcp({
        "jsonrpc": "2.0",
        "id": 101,
        "method": "tools/call",
        "params": {
            "name": "ren.timer.set",
            "arguments": {"label": "MCP integration", "duration_seconds": 60},
        },
    })
    timer_response = json.loads(str(connection.sent[-1]))["payload"]["result"]
    timer = json.loads(timer_response["content"][0]["text"])
    assert timer["label"] == "MCP integration"

    await session._handle_mcp({
        "jsonrpc": "2.0",
        "id": 102,
        "method": "tools/call",
        "params": {
            "name": "ren.timer.cancel",
            "arguments": {"timer_id": timer["id"]},
        },
    })
    cancelled_response = json.loads(str(connection.sent[-1]))["payload"]["result"]
    cancelled = json.loads(cancelled_response["content"][0]["text"])
    assert cancelled["state"] == "cancelled"

    await session._handle_mcp({
        "jsonrpc": "2.0",
        "id": 104,
        "method": "tools/call",
        "params": {"name": "ren.mcp.health", "arguments": {}},
    })
    health_response = json.loads(str(connection.sent[-1]))["payload"]["result"]
    health_from_mcp = json.loads(health_response["content"][0]["text"])
    assert health_from_mcp["contract_healthy"] is True

    await session._handle_mcp({
        "jsonrpc": "2.0",
        "id": 103,
        "method": "tools/call",
        "params": {
            "name": "ren.timer.set",
            "arguments": {"duration_seconds": "not-a-number"},
        },
    })
    invalid = json.loads(str(connection.sent[-1]))["payload"]
    assert invalid["error"]["code"] == -32602
    assert session.mcp_tool_calls == 5
    assert session.mcp_tool_failures == 1

    health = await router.mcp_health()
    assert health["contract_healthy"] is True
    assert health["roles"]["presence"]["largest_page_bytes"] < 8000
    assert all(report["contract_healthy"] for report in health["roles"].values())


@pytest.mark.parametrize(
    "text",
    [
        "Ren, open the project",
        "Hey Wren please do this",
        "okay rain, what is running?",
        "रेन यह खोलो",
    ],
)
def test_wake_word_accepts_configured_asr_variants_as_an_opening_address(
    text: str,
) -> None:
    session, _ = make_session(wake_words=("ren", "wren", "rain", "रेन"))

    assert session._has_wake_word(text)


def test_opening_asr_variant_after_filler_is_normalized_to_ren() -> None:
    session, _ = make_session(wake_words=("ren", "wren", "rain", "रेन"))

    assert session._normalize_transcript("Hey Wren, project kholo") == (
        "Hey Ren, project kholo"
    )


@pytest.mark.parametrize(
    "text",
    ["", "background conversation", "it might rain tomorrow", "my friend Ren called"],
)
def test_wake_word_rejects_silence_and_background_mentions(text: str) -> None:
    session, _ = make_session(wake_words=("ren", "wren", "rain", "रेन"))

    assert not session._has_wake_word(text)


@pytest.mark.asyncio
async def test_non_wake_transcript_is_silenced_and_listening_continues() -> None:
    session, connection = make_session(wake_words=("ren",))
    await session.start_listening("auto", continuous=True)

    assert not await session._handle_stt({"type": "stt", "text": "background audio"})

    assert session.listening
    assert not session.speaking
    assert session.ignored_stt_messages == 1
    assert session._suppress_response
    messages = json_messages(connection)
    assert [message["type"] for message in messages] == ["listen", "abort", "listen"]
    assert messages[1]["reason"] == "wake_word_not_detected"


@pytest.mark.asyncio
async def test_empty_transcript_never_becomes_a_turn_in_continuous_mode() -> None:
    session, connection = make_session()
    await session.start_listening("auto", continuous=True)

    assert not await session._handle_stt({"type": "stt", "text": "   "})

    assert session.listening
    assert session._suppress_response
    messages = json_messages(connection)
    assert [message["type"] for message in messages] == ["listen", "abort", "listen"]
    assert messages[1]["reason"] == "empty_transcript"


@pytest.mark.asyncio
async def test_unsolicited_tts_is_silenced_and_listening_continues() -> None:
    session, connection = make_session()
    await session.start_listening("auto", continuous=True)

    await session._handle_conversation_event({"type": "tts", "state": "start"})

    assert session.listening
    assert not session.speaking
    assert session._suppress_response
    messages = json_messages(connection)
    assert [message["type"] for message in messages] == ["listen", "abort", "listen"]
    assert messages[1]["reason"] == "no_user_turn"


@pytest.mark.asyncio
async def test_wake_transcript_allows_the_response() -> None:
    session, connection = make_session(wake_words=("ren",))
    await session.start_listening("auto", continuous=True)

    assert await session._handle_stt({"type": "stt", "text": "Ren, help me"})
    await session._handle_conversation_event({"type": "tts", "state": "start"})

    assert session.speaking
    assert not session._suppress_response
    assert [message["type"] for message in json_messages(connection)] == ["listen"]


@pytest.mark.asyncio
async def test_local_wake_allows_command_when_cloud_asr_omits_the_name() -> None:
    session, _ = make_session(wake_words=("ren",))
    await session.start_listening("auto", continuous=True)
    session.authorize_local_wake("REN")

    assert await session._handle_stt({"type": "stt", "text": "open the project"})


def json_messages(connection: FakeConnection) -> list[dict[str, Any]]:
    return [json.loads(item) for item in connection.sent if isinstance(item, str)]


@pytest.mark.asyncio
async def test_auto_conversation_resumes_listening_after_tts_stop() -> None:
    session, connection = make_session()

    await session.start_listening("auto", continuous=True)
    assert await session._handle_stt({"type": "stt", "text": "hello"})
    await session._handle_conversation_event({"type": "tts", "state": "start"})
    assert session.speaking
    assert not session.listening

    await session._handle_conversation_event({"type": "tts", "state": "stop"})

    assert session.listening
    assert not session.speaking
    assert [message["type"] for message in json_messages(connection)] == [
        "listen",
        "listen",
    ]


@pytest.mark.asyncio
async def test_user_interruption_aborts_and_reopens_auto_listen() -> None:
    session, connection = make_session()
    await session.start_listening("auto", continuous=True)
    assert await session._handle_stt({"type": "stt", "text": "hello"})
    await session._handle_conversation_event({"type": "tts", "state": "start"})

    assert not await session.send_audio(b"speaker echo")
    await session.interrupt_speaking()

    assert session.listening
    assert not session.speaking
    messages = json_messages(connection)
    assert [message["type"] for message in messages] == ["listen", "abort", "listen"]
    assert messages[1]["reason"] == "user_interruption"
    assert not any(isinstance(item, bytes) for item in connection.sent)


@pytest.mark.asyncio
async def test_realtime_mode_keeps_listening_during_tts_when_aec_is_available() -> None:
    session, connection = make_session()

    await session.start_listening("realtime", continuous=True)
    assert await session._handle_stt({"type": "stt", "text": "hello"})
    await session._handle_conversation_event({"type": "tts", "state": "start"})

    assert session.listening
    assert session.speaking
    assert await session.send_audio(b"aec-clean microphone")

    await session._handle_conversation_event({"type": "tts", "state": "stop"})
    assert session.listening
    assert not session.speaking
    assert [message["type"] for message in json_messages(connection)] == ["listen"]
    assert connection.sent[-1] == b"aec-clean microphone"


@pytest.mark.asyncio
async def test_manual_turn_is_committed_and_realtime_resumes_after_reply() -> None:
    session, connection = make_session()

    await session.start_listening("manual", continuous=False)
    assert await session._handle_stt({"type": "stt", "text": "timer complete"})
    await session.finish_manual_turn(resume_mode="realtime")

    messages = json_messages(connection)
    assert [(message["type"], message.get("state")) for message in messages] == [
        ("listen", "start"),
        ("listen", "stop"),
    ]
    assert not session.listening
    assert session.continuous_listening

    await session._handle_conversation_event({"type": "tts", "state": "start"})
    assert not session.listening
    await session._handle_conversation_event({"type": "tts", "state": "stop"})

    assert session.listening
    assert json_messages(connection)[-1] == {
        "session_id": "test-session",
        "type": "listen",
        "state": "start",
        "mode": "realtime",
    }


@pytest.mark.asyncio
async def test_operator_dispatch_uses_finalized_manual_push_to_talk() -> None:
    class FakeOperatorSession:
        connected = True
        mcp_initialized = True
        listening = False

        def __init__(self) -> None:
            self.calls: list[tuple[str, Any]] = []

        async def start_listening(self, mode: str, *, continuous: bool) -> None:
            self.calls.append(("start", (mode, continuous)))
            self.listening = True

        async def finish_manual_turn(self, *, resume_mode: str | None = None) -> None:
            self.calls.append(("finish", resume_mode))
            self.listening = False

    class FakeEvents:
        async def request_shell(self, name: str, arguments: dict[str, Any], *, timeout: float) -> dict[str, Any]:
            assert name == "ren.audio.inject"
            assert arguments["role"] == "operator"
            assert "ren jobs claim" in arguments["text"]
            return {"ok": True}

    session = FakeOperatorSession()
    manager = object.__new__(XiaoZhiManager)
    manager.sessions = {AgentRole.OPERATOR: session}
    manager.events = FakeEvents()

    assert await manager.dispatch_operator_job(JobRecord(goal="Safe diagnostic"))
    assert session.calls == [
        ("start", ("manual", False)),
        ("finish", None),
    ]


@pytest.mark.asyncio
async def test_research_dispatch_uses_its_private_manual_channel() -> None:
    class FakeResearchSession:
        connected = True
        mcp_initialized = True
        listening = False

        def __init__(self) -> None:
            self.calls: list[tuple[str, Any]] = []

        async def start_listening(self, mode: str, *, continuous: bool) -> None:
            self.calls.append(("start", (mode, continuous)))
            self.listening = True

        async def finish_manual_turn(self, *, resume_mode: str | None = None) -> None:
            self.calls.append(("finish", resume_mode))
            self.listening = False

    class FakeEvents:
        async def request_shell(
            self,
            name: str,
            arguments: dict[str, Any],
            *,
            timeout: float,
        ) -> dict[str, Any]:
            assert name == "ren.audio.inject"
            assert arguments["role"] == "research"
            assert "missions claim" in arguments["text"]
            return {"ok": True}

    session = FakeResearchSession()
    manager = object.__new__(XiaoZhiManager)
    manager.sessions = {AgentRole.RESEARCH: session}
    manager.events = FakeEvents()

    assert await manager.dispatch_research_mission()
    assert session.calls == [
        ("start", ("manual", False)),
        ("finish", None),
    ]


@pytest.mark.asyncio
async def test_manager_starts_paired_roles_concurrently() -> None:
    active = 0
    peak_active = 0

    release = asyncio.Event()

    async def connect(role: AgentRole, *, refresh: bool) -> None:
        nonlocal active, peak_active
        active += 1
        peak_active = max(peak_active, active)
        await release.wait()
        active -= 1

    class FakeXiaoZhiSettings:
        auto_connect = True

    class FakeSettings:
        xiaozhi = FakeXiaoZhiSettings()

    def identity(role: AgentRole) -> IdentityRecord:
        return IdentityRecord(
            role=role,
            device_id=f"02:00:00:00:00:0{len(role.value)}",
            client_id=f"test-{role.value}",
            serial_number=f"SN-{role.value}",
            hmac_key="test-key",
            paired=True,
        )

    manager = object.__new__(XiaoZhiManager)
    manager.settings = FakeSettings()
    manager._connect = connect
    manager._startup_tasks = {}
    manager.identities = {
        AgentRole.PRESENCE: identity(AgentRole.PRESENCE),
        AgentRole.OPERATOR: identity(AgentRole.OPERATOR),
    }
    manager._desired_connected = {role: False for role in AgentRole}

    await asyncio.wait_for(manager.start(), timeout=0.5)
    await asyncio.sleep(0)
    assert peak_active == 2
    release.set()
    await asyncio.gather(*manager._startup_tasks.values())


@pytest.mark.asyncio
async def test_internal_presence_marker_expires_and_does_not_hide_user_turn() -> None:
    class FakeEvents:
        async def broadcast(self, message: dict[str, Any]) -> None:
            return None

    observed: list[dict[str, Any]] = []

    async def observer(role: AgentRole, message: dict[str, Any]) -> None:
        observed.append(message)

    manager = object.__new__(XiaoZhiManager)
    manager.events = FakeEvents()
    manager._conversation_observer = observer
    manager._operator_ready = None
    manager._internal_presence_turn = True
    manager._internal_presence_deadline = asyncio.get_running_loop().time() - 1

    await manager._on_json(AgentRole.PRESENCE, {"type": "stt", "text": "real user turn"})

    assert observed == [{"type": "stt", "text": "real user turn"}]
    assert manager._internal_presence_turn is False


@pytest.mark.asyncio
async def test_speech_watchdog_recovers_without_microphone_frames() -> None:
    session, connection = make_session(wake_words=("ren",))
    resumed = asyncio.Event()

    async def observe(role: AgentRole, message: dict[str, Any]) -> None:
        if message.get("_watchdog"):
            resumed.set()

    session.on_json = observe
    session.continuous_listening = True
    session._resume_after_response = True
    session._wake_authorized = True
    session.speaking = True
    session.listening = False
    session._last_tts_audio_at = session._speaking_started_at = (
        asyncio.get_running_loop().time() - 11
    )
    watchdog = asyncio.create_task(session._watch_speech())
    try:
        await asyncio.wait_for(resumed.wait(), timeout=2)
        assert session.listening
        assert not session.speaking
        assert not session._resume_after_response
        assert not session._wake_authorized
        assert json.loads(connection.sent[-1])["state"] == "start"
    finally:
        watchdog.cancel()
        await asyncio.gather(watchdog, return_exceptions=True)


@pytest.mark.asyncio
async def test_speech_watchdog_preserves_short_network_gaps() -> None:
    session, connection = make_session()
    session.speaking = True
    session._last_tts_audio_at = session._speaking_started_at = (
        asyncio.get_running_loop().time() - 4
    )
    await session._recover_stalled_speech()
    assert session.speaking
    assert not connection.sent


@pytest.mark.asyncio
@pytest.mark.parametrize("wake_words", [(), ("ren",)])
async def test_cloud_instructions_match_configured_wake_mode(wake_words: tuple[str, ...]) -> None:
    session, connection = make_session(wake_words=wake_words)
    await session._handle_mcp({
        "jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}
    })
    instructions = json.loads(connection.sent[-1])["payload"]["result"]["instructions"]
    assert ("without requiring a wake word" in instructions) is (not wake_words)
    assert ("user enabled wake-word mode" in instructions) is bool(wake_words)


@pytest.mark.asyncio
async def test_disconnect_cancels_pending_cloud_reconnect() -> None:
    manager = object.__new__(XiaoZhiManager)
    role = AgentRole.PRESENCE
    session, _ = make_session()
    manager.identities = {role: session.identity}
    manager._desired_connected = {role: True}
    manager._connection_locks = {role: asyncio.Lock()}
    manager._startup_tasks = {}
    manager._pairing_tasks = {}
    manager.sessions = {}
    manager._stopping = False
    manager._set_state = ignore_json
    calls = []

    async def connect(role: AgentRole, *, refresh: bool) -> None:
        calls.append(role)

    manager._connect = connect
    pending = asyncio.create_task(manager._reconnect(role))
    manager._reconnect_tasks = {role: pending}
    await asyncio.sleep(0)
    await manager.disconnect(role)
    assert pending.cancelled()
    assert not calls
    assert not manager._desired_connected[role]


@pytest.mark.asyncio
async def test_concurrent_connect_requests_are_serialized() -> None:
    manager = object.__new__(XiaoZhiManager)
    role = AgentRole.PRESENCE
    manager._desired_connected = {role: True}
    manager._connection_locks = {role: asyncio.Lock()}
    manager._stopping = False
    calls = 0
    active = 0
    peak = 0

    async def connect(role: AgentRole, *, refresh: bool) -> dict[str, Any]:
        nonlocal calls, active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        calls += 1
        active -= 1
        return {"connected": True}

    manager._connect_locked = connect
    await asyncio.gather(manager.connect(role), manager.connect(role))
    assert peak == 1
    assert calls == 2


@pytest.mark.asyncio
async def test_cloud_start_failure_schedules_retry() -> None:
    manager = object.__new__(XiaoZhiManager)
    session, _ = make_session()
    scheduled = []

    async def fail(role: AgentRole, *, refresh: bool) -> None:
        raise OSError("offline")

    async def state(role: AgentRole, state: Any, error: str) -> None:
        assert error == "offline"

    manager._connect = fail
    manager._set_state = state
    manager._schedule_reconnect = scheduled.append
    await manager._start_paired_role(AgentRole.PRESENCE, session.identity)
    assert scheduled == [AgentRole.PRESENCE]


@pytest.mark.asyncio
async def test_slow_tool_does_not_block_speech_and_is_cancelled_on_disconnect() -> None:
    session, _ = make_session()
    tool_started = asyncio.Event()
    tool_cancelled = asyncio.Event()
    heard_audio = asyncio.Event()

    class SlowTools(FakeTools):
        async def call_tool(self, *args: Any) -> dict[str, Any]:
            tool_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                tool_cancelled.set()

    class StreamingConnection(FakeConnection):
        def __init__(self) -> None:
            super().__init__()
            self.frames = asyncio.Queue()

        def __aiter__(self):
            return self

        async def __anext__(self):
            return await self.frames.get()

        async def close(self) -> None:
            pass

    async def audio(role: AgentRole, frame: bytes) -> None:
        assert frame == b"speech"
        heard_audio.set()

    connection = StreamingConnection()
    session.connection = connection
    session.tools = SlowTools()
    session.on_audio = audio
    session._receive_task = asyncio.create_task(session._receive_loop())
    await connection.frames.put(json.dumps({
        "type": "mcp", "payload": {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "slow"},
        },
    }))
    try:
        await asyncio.wait_for(tool_started.wait(), timeout=0.5)
        await connection.frames.put(b"speech")
        await asyncio.wait_for(heard_audio.wait(), timeout=0.5)
    finally:
        await session.disconnect()
    assert tool_cancelled.is_set()
    assert not session._tool_tasks


@pytest.mark.asyncio
async def test_internal_presence_marker_clears_on_tts_stop() -> None:
    class FakeEvents:
        async def broadcast(self, message: dict[str, Any]) -> None:
            return None

    observed: list[dict[str, Any]] = []

    async def observer(role: AgentRole, message: dict[str, Any]) -> None:
        observed.append(message)

    manager = object.__new__(XiaoZhiManager)
    manager.events = FakeEvents()
    manager._conversation_observer = observer
    manager._operator_ready = None
    manager._internal_presence_turn = True
    manager._internal_presence_deadline = asyncio.get_running_loop().time() + 30

    await manager._on_json(AgentRole.PRESENCE, {"type": "tts", "state": "stop"})

    assert observed[0]["_ren_internal"] is True
    assert manager._internal_presence_turn is False


@pytest.mark.asyncio
async def test_telegram_turn_uses_exact_text_probe_instead_of_audio_round_trip() -> None:
    captured: list[str] = []

    class FakePresenceSession:
        connected = True
        mcp_initialized = True
        speaking = False

        async def trigger_text_probe(self, text: str) -> None:
            captured.append(text)

    manager = object.__new__(XiaoZhiManager)
    manager.sessions = {AgentRole.PRESENCE: FakePresenceSession()}
    manager._internal_presence_turn = False
    manager._internal_presence_deadline = 0.0

    accepted = await manager.notify_external_message(
        "telegram-request-42", "Please send a concise reply.", attempt=1
    )

    assert accepted is True
    assert len(captured) == 1
    assert "telegram-request-42" in captured[0]
    assert "Please send a concise reply." in captured[0]
    assert manager._internal_presence_turn is True
