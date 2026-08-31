import asyncio
import json
from typing import Any

import pytest

from ren_core.models import AgentRole, JobRecord
from ren_core.xiaozhi.identity import IdentityRecord
from ren_core.xiaozhi.manager import XiaoZhiManager
from ren_core.xiaozhi.session import XiaoZhiSession


class FakeConnection:
    def __init__(self) -> None:
        self.sent: list[str | bytes] = []

    async def send(self, payload: str | bytes) -> None:
        self.sent.append(payload)


class FakeTools:
    async def configure_capabilities(self, role: AgentRole, capabilities: dict[str, Any]) -> None:
        pass

    async def list_tools(self, role: AgentRole) -> list[dict[str, Any]]:
        return []

    async def call_tool(
        self, role: AgentRole, name: str, arguments: dict[str, Any]
    ) -> dict[str, Any]:
        return {}


async def ignore_json(role: AgentRole, message: dict[str, Any]) -> None:
    pass


async def ignore_audio(role: AgentRole, frame: bytes) -> None:
    pass


def make_session() -> tuple[XiaoZhiSession, FakeConnection]:
    identity = IdentityRecord(
        role=AgentRole.PRESENCE,
        device_id="02:00:00:00:00:01",
        client_id="test-client",
        serial_number="SN-TEST",
        hmac_key="test-key",
    )
    session = XiaoZhiSession(
        AgentRole.PRESENCE, identity, FakeTools(), ignore_json, ignore_audio
    )
    connection = FakeConnection()
    session.connection = connection  # type: ignore[assignment]
    session.session_id = "test-session"
    return session, connection


def json_messages(connection: FakeConnection) -> list[dict[str, Any]]:
    return [json.loads(item) for item in connection.sent if isinstance(item, str)]


@pytest.mark.asyncio
async def test_auto_conversation_resumes_listening_after_tts_stop() -> None:
    session, connection = make_session()

    await session.start_listening("auto", continuous=True)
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
