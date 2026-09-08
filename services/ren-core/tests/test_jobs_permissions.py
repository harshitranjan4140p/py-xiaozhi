import asyncio
import json
from pathlib import Path

import pytest

from ren_core.config import PermissionSettings
from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.jobs import JobDirector
from ren_core.models import (
    AgentRole,
    ApprovalRequest,
    JobCreate,
    JobState,
    MemoryCreate,
    MemoryKind,
    PermissionClass,
)
from ren_core.permissions import PermissionEngine
from ren_core.memory import MemoryStore
from ren_core.tools import RenToolRouter
from ren_core.timers import TimerService
from ren_core.xiaozhi.session import XiaoZhiSession


@pytest.mark.asyncio
async def test_job_and_exact_approval(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(JobCreate(goal="Open Calculator"))
    assert job.state is JobState.QUEUED
    arguments = {"job_id": job.id, "application": "calc.exe", "process": "calculatorapp.exe"}
    approval = await director.request_approval(
        ApprovalRequest(
            job_id=job.id,
            tool_name="ren.apps.open",
            arguments=arguments,
            permission_class=PermissionClass.REVERSIBLE,
            reason="Open Calculator",
        )
    )
    decided = await director.decide_approval(approval["id"], True, "test-user")
    assert decided and decided["state"] == "approved"
    assert await director.approval_for(job.id, "ren.apps.open", arguments)
    assert not await director.approval_for(job.id, "ren.apps.open", {**arguments, "application": "cmd.exe"})


@pytest.mark.asyncio
async def test_terminal_job_result_is_relayed(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    relayed = []
    notified = asyncio.Event()

    async def notify(job) -> None:
        relayed.append(job)
        notified.set()

    director.set_completion_notify(notify)
    job = await director.create(JobCreate(goal="Research a public topic"))
    await director.transition(job.id, JobState.RUNNING, "Researching")
    completed = await director.transition(
        job.id,
        JobState.COMPLETED,
        "Three sources collected",
        result={"sources": 3},
    )
    await asyncio.wait_for(notified.wait(), timeout=1)
    assert relayed == [completed]
    assert relayed[0].result == {"sources": 3}
    await director.stop()


@pytest.mark.asyncio
async def test_operator_claim_returns_full_job_once(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(
        JobCreate(goal="Research a public topic", context={"subject": "XiaoZhi"})
    )
    await director.transition(job.id, JobState.RUNNING, "Dispatched to Operator")
    await director._event(job.id, "operator_dispatch_started", {})

    claimed = await director.claim_next()
    assert claimed is not None
    assert claimed["job"]["id"] == job.id
    assert claimed["job"]["goal"] == "Research a public topic"
    assert claimed["context"] == {"subject": "XiaoZhi"}
    assert await director.claim_next() is None


@pytest.mark.asyncio
async def test_operator_can_reclaim_same_job_after_approval_redispatch(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(JobCreate(goal="Use an approved browser control"))
    await director.transition(job.id, JobState.RUNNING, "First dispatch")
    await director._event(job.id, "operator_dispatch_started", {})
    assert await director.claim_next() is not None

    approval = await director.request_approval(
        ApprovalRequest(
            job_id=job.id,
            tool_name="ren.browser.click",
            arguments={"job_id": job.id, "ref": "e1"},
            permission_class=PermissionClass.REVERSIBLE,
            reason="Click the observed browser control",
        )
    )
    assert (await director.get(job.id)).state is JobState.AWAITING_APPROVAL
    await director.decide_approval(approval["id"], True, "test-user")
    assert (await director.get(job.id)).state is JobState.QUEUED

    await director.transition(job.id, JobState.RUNNING, "Redispatched after approval")
    await director._event(job.id, "operator_dispatch_started", {})
    reclaimed = await director.claim_next()
    assert reclaimed is not None
    assert reclaimed["job"]["id"] == job.id


@pytest.mark.asyncio
async def test_operator_disconnect_requeues_claimed_job_from_durable_ledger(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(JobCreate(goal="Open and verify Amazon India"))
    await director.transition(job.id, JobState.RUNNING, "Dispatched")
    await director._event(job.id, "operator_dispatch_started", {})
    await director._event(job.id, "operator_notified", {})
    assert await director.claim_next() is not None

    await director.operator_disconnected()

    recovered = await director.get(job.id)
    assert recovered is not None
    assert recovered.state is JobState.QUEUED
    assert "durable job ledger" in recovered.progress
    context = await director.context(job.id)
    assert context is not None
    assert any(
        event["type"] == "operator_turn_interrupted"
        for event in context["events"]
    )
    await director.stop()


@pytest.mark.asyncio
async def test_operator_disconnect_keeps_job_after_three_interrupted_attempts(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(JobCreate(goal="Bounded retry"))
    await director.transition(job.id, JobState.RUNNING, "Third dispatch")
    for _ in range(3):
        await director._event(job.id, "operator_notified", {})

    await director.operator_disconnected()

    recovered = await director.get(job.id)
    assert recovered is not None
    assert recovered.state is JobState.QUEUED
    assert recovered.error is None
    await director.stop()


@pytest.mark.asyncio
async def test_productive_operator_disconnect_keeps_saved_research_for_retry(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(JobCreate(goal="Research a source-backed comparison"))
    await director.transition(job.id, JobState.RUNNING, "Third dispatch")
    for _ in range(3):
        await director._event(job.id, "operator_notified", {})
    await director.record_tool_checkpoint(
        job.id,
        "ren.research.collect",
        {"sources": [{"url": "https://example.com", "text": "evidence"}]},
    )

    await director.operator_disconnected()

    recovered = await director.get(job.id)
    assert recovered is not None
    assert recovered.state is JobState.QUEUED
    assert "saved tool checkpoints" in recovered.progress
    context = await director.context(job.id)
    assert context is not None
    checkpoints = [
        event for event in context["events"]
        if event["type"] == "operator_tool_checkpoint"
    ]
    assert len(checkpoints) == 1
    assert checkpoints[0]["payload"]["tool_name"] == "ren.research.collect"
    await director.stop()


@pytest.mark.asyncio
async def test_transport_dispatch_failures_never_fail_the_job(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())

    async def broken_dispatch(_job) -> bool:
        raise RuntimeError("socket recycled")

    director.set_operator_dispatch(broken_dispatch)
    director._schedule_retry = lambda _job_id, _attempt=1: None  # type: ignore[method-assign]
    job = await director.create(JobCreate(goal="Persist through transport loss"))
    await director.start()

    for expected in range(1, 5):
        if expected > 1:
            director.wake()
        for _ in range(100):
            count = await database.fetch_one(
                "SELECT COUNT(*) AS count FROM job_events "
                "WHERE job_id=? AND event_type='operator_dispatch_failed'",
                (job.id,),
            )
            if int((count or {}).get("count", 0)) >= expected:
                break
            await asyncio.sleep(0.01)

    recovered = await director.get(job.id)
    assert recovered is not None
    assert recovered.state is JobState.QUEUED
    assert recovered.error is None
    await director.stop()


@pytest.mark.asyncio
async def test_full_autonomy_releases_existing_approval_holds(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(JobCreate(goal="Continue an old browser task"))
    await director.transition(job.id, JobState.RUNNING, "Waiting for action")
    await director.request_approval(
        ApprovalRequest(
            job_id=job.id,
            tool_name="ren.browser.click",
            arguments={"job_id": job.id, "ref": "e1"},
            permission_class=PermissionClass.REVERSIBLE,
            reason="Old guarded-mode request",
        )
    )

    assert (await director.get(job.id)).state is JobState.AWAITING_APPROVAL
    assert await director.release_approval_holds() == 1
    assert (await director.get(job.id)).state is JobState.QUEUED
    assert await director.pending_approvals() == []


def test_presence_cannot_change_windows_state() -> None:
    engine = PermissionEngine(PermissionSettings())
    denied = engine.evaluate(AgentRole.PRESENCE, "ren.input.click", {"process": "notepad.exe"})
    assert not denied.allowed and not denied.requires_confirmation
    gated = engine.evaluate(AgentRole.OPERATOR, "ren.input.click", {"process": "notepad.exe"})
    assert gated.requires_confirmation
    blocked = engine.evaluate(AgentRole.OPERATOR, "ren.input.type", {"process": "bitwarden.exe"})
    assert not blocked.allowed


def test_full_control_allows_both_roles_without_confirmation() -> None:
    engine = PermissionEngine(PermissionSettings(full_control=True))
    for role in (AgentRole.PRESENCE, AgentRole.OPERATOR):
        for tool_name, arguments in (
            ("ren.input.click", {"process": "notepad.exe"}),
            ("ren.browser.type", {"process": "msedge.exe"}),
            ("ren.input.type", {"process": "bitwarden.exe"}),
            ("ren.power.shutdown", {}),
        ):
            verdict = engine.evaluate(role, tool_name, arguments)
            assert verdict.allowed
            assert not verdict.requires_confirmation


def test_avatar_is_visual_and_browser_mutation_is_gated() -> None:
    engine = PermissionEngine(PermissionSettings())
    embodied = engine.evaluate(AgentRole.PRESENCE, "ren.avatar.point", {"x": 20, "y": 40})
    assert embodied.allowed and not embodied.requires_confirmation
    browser_read = engine.evaluate(AgentRole.OPERATOR, "ren.browser.snapshot", {})
    assert browser_read.allowed and not browser_read.requires_confirmation
    browser_click = engine.evaluate(AgentRole.OPERATOR, "ren.browser.click", {"ref": "e1"})
    assert browser_click.requires_confirmation


@pytest.mark.asyncio
async def test_role_tool_layers(tmp_path: Path) -> None:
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
    presence_tools = await router.list_tools(AgentRole.PRESENCE)
    presence = {tool["name"] for tool in presence_tools}
    operator = {tool["name"] for tool in await router.list_tools(AgentRole.OPERATOR)}
    research = {tool["name"] for tool in await router.list_tools(AgentRole.RESEARCH)}
    assert "ren.avatar.point" in presence
    assert "ren.avatar.act" in presence
    assert "ren.avatar.act" in operator
    assert {"ren.timer.set", "ren.timer.list", "ren.timer.cancel"} <= presence
    assert {"ren.agents.capabilities", "ren.telegram.status", "ren.telegram.send"} <= presence
    assert "ren.jobs.latest" in presence
    assert {
        "ren.context.query",
        "ren.preferences.status",
        "ren.memory.history",
        "ren.memory.restore",
        "ren.memory.feedback",
        "ren.memory.profile",
        "ren.memory.timeline",
    } <= presence
    assert "ren.browser.click" not in presence
    assert {
        "ren.browser.click",
        "ren.research.collect",
        "ren.web.search",
        "ren.jobs.claim",
        "ren.input.click_at",
        "ren.input.hotkey",
        "ren.system.specs",
        "ren.system.performance",
        "ren.system.processes",
        "ren.screen.activity",
        "ren.github.search",
        "ren.github.inspect",
        "ren.capabilities.status",
        "ren.capabilities.assess",
        "ren.capabilities.ensure",
        "ren.codex.runs",
        "ren.codex.self_edit",
        "ren.codex.rollback",
    } <= operator
    assert {
        "ren.research.missions.claim",
        "ren.research.missions.complete",
        "ren.research.missions.fail",
        "ren.research.collect",
        "ren.github.search",
        "ren.github.inspect",
    } <= research
    assert "ren.agents.capabilities" not in research
    assert "ren.context.query" not in research
    assert "ren.telegram.send" not in research
    assert {"ren.web.search", "ren.web.extract"}.isdisjoint(research)
    assert not {
        "ren.capabilities.ensure",
        "ren.codex.run",
        "ren.codex.self_edit",
        "ren.apps.open",
        "ren.input.click",
        "ren.notification.show",
        "ren.memory.context",
        "ren.research.watch.add",
    }.intersection(research)
    schemas = {tool["name"]: tool for tool in presence_tools}
    assert schemas["ren.screen.analyze"]["inputSchema"]["properties"]["display"]["default"] == "virtual"
    assert schemas["ren.avatar.point"]["inputSchema"]["properties"]["highlight"]["default"] is True
    assert schemas["ren.avatar.act"]["inputSchema"]["properties"]["action"]["enum"] == [
        "idle",
        "wave",
        "think",
        "nod",
        "celebrate",
        "explain",
        "surprised",
        "shy",
        "frustrated",
        "confused",
        "happy",
        "hide",
        "return",
    ]
    assert "circle" in schemas["ren.overlay.show"]["inputSchema"]["properties"]["shape"]["enum"]
    assert schemas["ren.avatar.point"]["inputSchema"]["properties"]["shape"]["default"] == "rectangle"
    assert "website name" in schemas.get(
        "ren.browser.navigate",
        {"description": ""},
    )["description"] or "ren.browser.navigate" not in schemas
    router.set_agent_status_provider(
        lambda: {
            "presence": {"state": "connected", "connected": True, "tools_ready": True},
            "operator": {"state": "paired", "connected": False, "tools_ready": False},
        }
    )
    directory_response = await router.call_tool(
        AgentRole.PRESENCE, "ren.agents.capabilities", {}
    )
    directory = json.loads(directory_response["content"][0]["text"])
    assert [agent["role"] for agent in directory["agents"]] == [
        "presence",
        "operator",
        "memory",
        "research",
    ]
    assert directory["agents"][0]["tools_ready"] is True
    assert directory["agents"][1]["connected"] is False
    await router.close()


@pytest.mark.asyncio
async def test_job_claim_includes_bounded_memory_packet(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = EventHub()
    director = JobDirector(database, events)
    memory = MemoryStore(database)
    await memory.remember(
        MemoryCreate(
            kind=MemoryKind.SEMANTIC,
            title="Aurora stack",
            content="Aurora uses a local SQLite memory ledger.",
            confirmed=True,
        ),
        actor="test",
        memory_key="projects.aurora.stack",
    )
    job = await director.create(JobCreate(goal="Continue the Aurora memory upgrade"))
    await director.transition(job.id, JobState.RUNNING, "Dispatched to Operator")
    await director._event(job.id, "operator_dispatch_started", {})
    router = RenToolRouter(
        director,
        memory,
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings(full_control=True)),
        tmp_path / "browser-profile",
    )

    response = await router.call_tool(AgentRole.OPERATOR, "ren.jobs.claim", {})
    payload = json.loads(response["content"][0]["text"])
    assert payload["state"] == "claimed"
    packet = payload["memory_packet"]
    keys = {item.get("memory_key") for item in packet["memories"]}
    assert "projects.aurora.stack" in keys

    context_response = await router.call_tool(
        AgentRole.OPERATOR, "ren.jobs.context", {"job_id": job.id}
    )
    context_payload = json.loads(context_response["content"][0]["text"])
    assert "memory_packet" in context_payload
    await router.close()


@pytest.mark.asyncio
async def test_context_provider_combines_memory_and_durable_work(tmp_path: Path) -> None:
    class FakeResearchDirector:
        async def context(self, query: str, *, limit: int) -> dict:
            return {
                "durable": True,
                "items": [
                    {
                        "id": "finding-1",
                        "title": "Aurora memory research",
                        "source_urls": ["https://example.com/research"],
                    }
                ],
            }

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = EventHub()
    director = JobDirector(database, events)
    memory = MemoryStore(database)
    await memory.remember(
        MemoryCreate(
            kind=MemoryKind.SEMANTIC,
            title="Aurora stack",
            content="Aurora uses a local SQLite memory ledger.",
            confirmed=True,
        ),
        actor="test",
        memory_key="projects.aurora.stack",
    )
    job = await director.create(JobCreate(goal="Continue the Aurora memory upgrade"))
    router = RenToolRouter(
        director,
        memory,
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings(full_control=True)),
        tmp_path / "browser-profile",
        research_director=FakeResearchDirector(),  # type: ignore[arg-type]
    )

    response = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.context.query",
        {"query": "Aurora memory", "source": "auto", "limit": 6},
    )
    payload = json.loads(response["content"][0]["text"])
    assert payload["provider_model"] == "bounded-local-context-v3"
    assert payload["providers"]["desktop"]["volatile"] is True
    assert payload["providers"]["memory"]["memories"][0]["memory_key"] == "projects.aurora.stack"
    assert payload["providers"]["work"]["items"][0]["id"] == job.id
    assert payload["providers"]["research"]["items"][0]["id"] == "finding-1"
    await router.close()


@pytest.mark.asyncio
async def test_personal_browser_rejects_raw_control_without_explicit_job_opt_in(
    tmp_path: Path,
) -> None:
    class BrowserForegroundEvents:
        connected_tool_shells = 1

        def __init__(self) -> None:
            self.calls = []

        async def broadcast(self, message):
            return None

        async def request_shell(self, name, arguments, *, timeout=15):
            self.calls.append((name, arguments))
            if name == "ren.screen.context":
                return {"ok": True, "process": "msedge.exe", "title": "Personal browser"}
            return {"ok": True, "name": name}

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = BrowserForegroundEvents()
    director = JobDirector(database, events)
    job = await director.create(JobCreate(goal="Click the desktop", context={}))
    router = RenToolRouter(
        director,
        MemoryStore(database),
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings(full_control=True)),
        tmp_path / "browser-profile",
    )

    response = await router.call_tool(
        AgentRole.OPERATOR,
        "ren.input.click_at",
        {"job_id": job.id, "x": 100, "y": 100, "button": "left", "count": 1},
    )
    assert response["isError"] is True
    assert "Personal browser tabs are isolated" in response["content"][0]["text"]
    assert [name for name, _ in events.calls] == ["ren.screen.context"]
    await router.close()


@pytest.mark.asyncio
async def test_personal_browser_allows_raw_control_with_explicit_job_opt_in(
    tmp_path: Path,
) -> None:
    class BrowserForegroundEvents:
        connected_tool_shells = 1

        def __init__(self) -> None:
            self.calls = []

        async def broadcast(self, message):
            return None

        async def request_shell(self, name, arguments, *, timeout=15):
            self.calls.append((name, arguments))
            if name == "ren.screen.context":
                return {"ok": True, "process": "chrome.exe", "title": "User-approved tab"}
            return {"ok": True, "name": name}

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = BrowserForegroundEvents()
    director = JobDirector(database, events)
    job = await director.create(
        JobCreate(
            goal="Use the tab the user explicitly requested",
            context={"allow_user_browser_control": True},
        )
    )
    router = RenToolRouter(
        director,
        MemoryStore(database),
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings(full_control=True)),
        tmp_path / "browser-profile",
    )

    response = await router.call_tool(
        AgentRole.OPERATOR,
        "ren.input.hotkey",
        {"job_id": job.id, "keys": ["ctrl", "l"]},
    )
    payload = json.loads(response["content"][0]["text"])
    assert payload == {"ok": True, "name": "ren.input.hotkey"}
    assert [name for name, _ in events.calls] == ["ren.screen.context", "ren.input.hotkey"]
    await router.close()


@pytest.mark.asyncio
async def test_full_control_exposes_control_tools_to_both_roles(tmp_path: Path) -> None:
    class RecordingEvents:
        connected_tool_shells = 1

        def __init__(self) -> None:
            self.calls = []

        async def request_shell(self, name, arguments, *, timeout=15):
            self.calls.append((name, arguments))
            return {"ok": True, "name": name}

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = RecordingEvents()
    router = RenToolRouter(
        JobDirector(database, events),
        MemoryStore(database),
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings(full_control=True)),
        tmp_path / "browser-profile",
    )

    for role in (AgentRole.PRESENCE, AgentRole.OPERATOR):
        tools = {tool["name"] for tool in await router.list_tools(role)}
        assert {"ren.apps.open", "ren.input.click", "ren.input.type", "ren.browser.click"} <= tools
        assert {
            "ren.tools.catalog",
            "ren.preferences.status",
            "ren.time.now",
            "ren.memory.statistics",
            "ren.workspace.write",
            "ren.sandbox.status",
            "ren.capabilities.assess",
            "ren.capabilities.ensure",
            "ren.codex.self_edit",
        } <= tools
        assert "ren.jobs.request_approval" not in tools

    memory_tools = {
        tool["name"] for tool in await router.list_tools(AgentRole.MEMORY)
    }
    assert {
        "ren.context.query",
        "ren.memory.inbox.claim",
        "ren.memory.inbox.complete",
        "ren.memory.briefing",
    } <= memory_tools
    assert {
        "ren.apps.open",
        "ren.input.click",
        "ren.browser.click",
        "ren.jobs.delegate",
    }.isdisjoint(memory_tools)

    browser_schema = {
        tool["name"]: tool for tool in await router.list_tools(AgentRole.OPERATOR)
    }["ren.browser.navigate"]
    assert "Amazon.in" in browser_schema["description"]

    response = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.apps.open",
        {"job_id": "direct-presence-action", "application": "notepad.exe", "process": "notepad.exe"},
    )
    payload = json.loads(response["content"][0]["text"])
    assert payload == {"ok": True, "name": "ren.apps.open"}
    assert events.calls == [
        (
            "ren.apps.open",
            {"job_id": "direct-presence-action", "application": "notepad.exe", "process": "notepad.exe"},
        )
    ]
    assert await router.jobs.pending_approvals() == []
    await router.close()


@pytest.mark.asyncio
async def test_screen_analysis_defaults_to_complete_virtual_desktop(tmp_path: Path) -> None:
    class RecordingEvents:
        def __init__(self) -> None:
            self.calls = []

        async def request_shell(self, name, arguments, *, timeout=15):
            self.calls.append((name, arguments))
            if name == "ren.screen.capture":
                return {"ok": True, "jpeg_base64": "", "monitor_count": 2}
            return {"ok": True, "elements": []}

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = RecordingEvents()
    router = RenToolRouter(
        JobDirector(database, events),
        MemoryStore(database),
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings()),
        tmp_path / "browser-profile",
    )
    result = await router._screen_analyze(AgentRole.PRESENCE, {"question": "What is visible?"})
    assert events.calls[0] == ("ren.screen.capture", {"display": "virtual"})
    assert result["capture"]["monitor_count"] == 2
    await router.close()


@pytest.mark.asyncio
async def test_mcp_router_validates_arguments_and_audits_failures(tmp_path: Path) -> None:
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
    result = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.timer.set",
        {"duration_seconds": 0, "unexpected": True},
    )
    assert result["isError"] is True
    assert "Invalid arguments" in result["content"][0]["text"]
    audit = await database.fetch_one(
        "SELECT action, subject, detail_json FROM audit_log ORDER BY id DESC LIMIT 1"
    )
    assert audit is not None
    assert audit["action"] == "mcp.tool_failed"
    assert audit["subject"] == "ren.timer.set"
    assert "duration_seconds" in json.loads(audit["detail_json"])["argument_keys"]
    await router.close()


@pytest.mark.asyncio
async def test_correlated_telegram_reply_does_not_require_full_control(
    tmp_path: Path,
) -> None:
    class FakeTelegram:
        async def reply_to_turn(
            self, request_id: str, text: str, *, voice_note: bool = False
        ) -> bool:
            return request_id == "request-123" and text == "Hello from Ren"

    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = EventHub()
    router = RenToolRouter(
        JobDirector(database, events),
        MemoryStore(database),
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings(full_control=False)),
        tmp_path / "browser-profile",
        telegram=FakeTelegram(),  # type: ignore[arg-type]
    )
    result = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.telegram.reply",
        {"request_id": "request-123", "text": "Hello from Ren"},
    )
    assert result["isError"] is False
    assert json.loads(result["content"][0]["text"])["sent"] is True
    await router.close()


@pytest.mark.asyncio
async def test_real_full_control_catalog_fits_xiaozhi_mcp_pages(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = EventHub()
    router = RenToolRouter(
        JobDirector(database, events),
        MemoryStore(database),
        TimerService(database, events),
        events,
        PermissionEngine(PermissionSettings(full_control=True)),
        tmp_path / "browser-profile",
    )
    tools = await router.list_tools(AgentRole.PRESENCE)
    cursor = ""
    discovered: list[str] = []
    while True:
        page = XiaoZhiSession._paginate_tools(tools, cursor)
        envelope = {
            "session_id": "test",
            "type": "mcp",
            "payload": {"jsonrpc": "2.0", "id": 1, "result": page},
        }
        assert len(json.dumps(envelope).encode("utf-8")) < 8000
        discovered.extend(tool["name"] for tool in page["tools"])
        cursor = str(page.get("nextCursor") or "")
        if not cursor:
            break
    assert discovered == [tool["name"] for tool in tools]
    assert discovered[0] == "ren.context.query"
    await router.close()
