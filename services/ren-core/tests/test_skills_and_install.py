from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from ren_core.capabilities import CapabilityService
from ren_core.config import PermissionSettings
from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.graph_memory import GraphMemoryService
from ren_core.jobs import JobDirector
from ren_core.memory import MemoryStore
from ren_core.models import AgentRole, PermissionClass
from ren_core.permissions import PermissionEngine
from ren_core.skills import SkillService
from ren_core.timers import TimerService
from ren_core.tools import RenToolRouter


@pytest.mark.asyncio
async def test_capability_install_package_ecosystems(tmp_path: Path) -> None:
    commands: list[list[str]] = []

    async def runner(cmd: list[str], timeout: int) -> dict[str, Any]:
        commands.append(cmd)
        return {"returncode": 0, "output": "installed successfully"}

    paths = {
        "npm.cmd": "C:/Program Files/nodejs/npm.cmd",
        "winget": "C:/tools/winget.exe",
        "git": "C:/tools/git.exe",
        "uv.exe": "C:/tools/uv.exe",
    }

    service = CapabilityService(
        tmp_path,
        executable_lookup=lambda name: paths.get(name),
        runner=runner,
    )

    # 1. Python package via uv
    res_py = await service.install_package("requests>=2.30", ecosystem="python")
    assert res_py["ok"] is True
    assert res_py["ecosystem"] == "python"
    assert any("requests>=2.30" in c for c in commands[-1])

    # 2. Node package via npm
    res_node = await service.install_package("typescript", ecosystem="node")
    assert res_node["ok"] is True
    assert res_node["ecosystem"] == "node"
    assert any("typescript" in c for c in commands[-1])

    # 3. Winget package
    res_winget = await service.install_package("7zip.7zip", ecosystem="winget")
    assert res_winget["ok"] is True
    assert res_winget["ecosystem"] == "winget"
    assert any("7zip.7zip" in c for c in commands[-1])

    # 4. Git clone
    res_git = await service.install_package("https://github.com/test/repo.git", ecosystem="git")
    assert res_git["ok"] is True
    assert res_git["ecosystem"] == "git"
    assert any("clone" in c for c in commands[-1])


@pytest.mark.asyncio
async def test_capability_search_packages_fallback(tmp_path: Path) -> None:
    service = CapabilityService(tmp_path)
    # Search should safely handle network/offline and return structured response
    res = await service.search_packages("pytest", ecosystem="python")
    assert "ok" in res
    assert "results" in res
    assert isinstance(res["results"], list)

    empty = await service.search_packages("", ecosystem="python")
    assert empty["ok"] is False


@pytest.mark.asyncio
async def test_skill_service_crud_and_execution(tmp_path: Path) -> None:
    db_path = tmp_path / "ren.db"
    db = Database(db_path)
    await db.initialize()

    caps = CapabilityService(tmp_path)
    graph = GraphMemoryService(db, tmp_path)
    await graph.initialize()

    skills_service = SkillService(db, tmp_path, caps, graph=graph)
    await skills_service.initialize()

    # 1. Create a custom skill
    calc_code = """
def run(args):
    a = args.get("a", 0)
    b = args.get("b", 0)
    return {"sum": a + b, "product": a * b}
"""
    schema = {
        "type": "object",
        "properties": {
            "a": {"type": "number"},
            "b": {"type": "number"},
        },
        "required": ["a", "b"],
    }
    create_res = await skills_service.create_skill(
        name="math_calc",
        description="Compute sum and product of two numbers",
        code=calc_code,
        runtime="python",
        parameters_schema=schema,
        source_role="operator",
    )
    assert create_res["ok"] is True
    assert create_res["name"] == "math_calc"
    assert create_res["tool_name"] == "ren.skill.math_calc"

    # Verify skill file on disk
    script_file = tmp_path / "skills" / "math_calc" / "main.py"
    assert script_file.exists()
    assert "def run(args):" in script_file.read_text(encoding="utf-8")

    # Verify planted into Graphify memory
    node = graph.graph.nodes.get("skill:math_calc")
    assert node is not None
    assert node["label"] == "math_calc"
    assert node["node_type"] == "skill"

    # 2. Run the custom skill
    run_res = await skills_service.run_skill("math_calc", {"a": 7, "b": 6})
    assert run_res["ok"] is True
    assert run_res["result"] == {"sum": 13, "product": 42}

    # 3. List skills
    list_res = await skills_service.list_skills()
    assert len(list_res) >= 1
    assert any(s["name"] == "math_calc" for s in list_res)

    # 4. Inspect skill
    inspect_res = await skills_service.inspect_skill("math_calc")
    assert inspect_res["ok"] is True
    assert inspect_res["skill"]["name"] == "math_calc"
    assert "def run(args):" in inspect_res["skill"]["code"]

    # 5. Delete skill
    del_res = await skills_service.delete_skill("math_calc")
    assert del_res["ok"] is True
    assert not script_file.exists()
    list_after = await skills_service.list_skills()
    assert not any(s["name"] == "math_calc" for s in list_after)


@pytest.mark.asyncio
async def test_tool_router_dynamic_skill_hot_loading(tmp_path: Path) -> None:
    db_path = tmp_path / "ren.db"
    db = Database(db_path)
    await db.initialize()

    caps = CapabilityService(tmp_path)
    graph = GraphMemoryService(db, tmp_path)
    await graph.initialize()

    skills_service = SkillService(db, tmp_path, caps, graph=graph)
    await skills_service.initialize()

    from ren_core.events import EventHub
    from ren_core.jobs import JobDirector
    from ren_core.memory import MemoryStore
    from ren_core.timers import TimerService

    events = EventHub()
    jobs = JobDirector(db, events)
    memory = MemoryStore(db)
    timers = TimerService(db, events)
    permissions = PermissionEngine(PermissionSettings(full_control=True))

    router = RenToolRouter(
        jobs,
        memory,
        timers,
        events,
        permissions,
        tmp_path / "browser-profile",
        tmp_path / "workspace",
        capabilities=caps,
        graph=graph,
        skills=skills_service,
    )

    # Initially, custom skill does not exist
    tools_before = await router.list_tools(AgentRole.OPERATOR)
    assert not any(t["name"] == "ren.skill.word_reverser" for t in tools_before)

    # Create skill via router handler _skills_create
    reverse_code = """
def run(args):
    text = args.get("text", "")
    return {"reversed": text[::-1]}
"""
    created = await router._skills_create(
        AgentRole.OPERATOR,
        {
            "name": "word_reverser",
            "description": "Reverse a text string",
            "code": reverse_code,
            "runtime": "python",
            "parameters_schema": {"type": "object", "properties": {"text": {"type": "string"}}},
        },
    )
    assert created["ok"] is True

    # Tool is now HOT-LOADED into router schemas and handlers!
    assert "ren.skill.word_reverser" in router._handlers
    assert "ren.skill.word_reverser" in router._schemas

    # Visible to Operator and Presence immediately
    tools_after = await router.list_tools(AgentRole.OPERATOR)
    tool_names = {t["name"] for t in tools_after}
    assert "ren.skill.word_reverser" in tool_names
    assert "ren.system.search_packages" in tool_names
    assert "ren.skills.create" in tool_names
    assert "ren.skills.run" in tool_names

    presence_tools = {t["name"] for t in await router.list_tools(AgentRole.PRESENCE)}
    assert "ren.skill.word_reverser" in presence_tools

    # Execute dynamically registered tool through call_tool!
    call_res = await router.call_tool(
        AgentRole.OPERATOR, "ren.skill.word_reverser", {"text": "autonomous ai"}
    )
    assert call_res["isError"] is False
    res_data = json.loads(call_res["content"][0]["text"])
    assert res_data["ok"] is True
    assert res_data["result"] == {"reversed": "ia suomonotua"}


def test_permissions_classification_for_skills() -> None:
    engine = PermissionEngine(PermissionSettings(full_control=False))

    # Read tools
    assert engine.classify("ren.skills.list") is PermissionClass.READ
    assert engine.classify("ren.skills.inspect") is PermissionClass.READ
    assert engine.classify("ren.system.search_packages") is PermissionClass.READ

    # Reversible tools
    assert engine.classify("ren.skills.create") is PermissionClass.REVERSIBLE
    assert engine.classify("ren.skills.delete") is PermissionClass.REVERSIBLE

    # External execution tools
    assert engine.classify("ren.skills.run") is PermissionClass.EXTERNAL
    assert engine.classify("ren.skill.custom_calc") is PermissionClass.EXTERNAL
    assert engine.classify("ren.system.install") is PermissionClass.EXTERNAL
    assert engine.classify("ren.shell.execute") is PermissionClass.EXTERNAL


@pytest.mark.asyncio
async def test_jarvis_skills_and_shell_execution(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    caps = CapabilityService(tmp_path)
    graph = GraphMemoryService(db, tmp_path)
    await graph.initialize()

    skills_service = SkillService(db, tmp_path, caps, graph=graph)
    await skills_service.initialize()

    # Verify all 6 Jarvis skills are seeded
    seeded = await skills_service.list_skills()
    seeded_names = {s["name"] for s in seeded}
    assert "jarvis_diagnostics" in seeded_names
    assert "jarvis_network_audit" in seeded_names
    assert "jarvis_media_control" in seeded_names
    assert "jarvis_weather_briefing" in seeded_names
    assert "jarvis_process_manager" in seeded_names
    assert "jarvis_file_finder" in seeded_names

    # Test executing jarvis_diagnostics
    diag = await skills_service.run_skill("jarvis_diagnostics")
    assert diag["ok"] is True
    assert "cpu_cores" in diag["result"]["telemetry"]
    assert "memory" in diag["result"]["telemetry"]

    # Test executing jarvis_network_audit
    net = await skills_service.run_skill("jarvis_network_audit")
    assert net["ok"] is True
    assert "hostname" in net["result"]["network"]

    # Test Router with ren.shell.execute
    events = EventHub()
    jobs = JobDirector(db, events)
    memory = MemoryStore(db)
    timers = TimerService(db, events)
    permissions = PermissionEngine(PermissionSettings(full_control=True))

    router = RenToolRouter(
        jobs,
        memory,
        timers,
        events,
        permissions,
        tmp_path / "browser-profile",
        tmp_path / "workspace",
        capabilities=caps,
        graph=graph,
        skills=skills_service,
    )

    operator_tools = {t["name"] for t in await router.list_tools(AgentRole.OPERATOR)}
    presence_tools = {t["name"] for t in await router.list_tools(AgentRole.PRESENCE)}
    assert "ren.shell.execute" in operator_tools
    assert "ren.shell.execute" in presence_tools
    assert "ren.skill.jarvis_diagnostics" in operator_tools
    assert "ren.skill.jarvis_diagnostics" in presence_tools

    # Execute shell command
    res = await router.call_tool(
        AgentRole.OPERATOR, "ren.shell.execute", {"command": "Write-Output 'Jarvis Online'"}
    )
    assert res["isError"] is False
    payload = json.loads(res["content"][0]["text"])
    assert payload["ok"] is True
    assert payload["stdout"] == "Jarvis Online"
    assert payload["returncode"] == 0
