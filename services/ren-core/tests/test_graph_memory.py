from __future__ import annotations

import json
from pathlib import Path

import pytest

from ren_core.capabilities import CapabilityService
from ren_core.database import Database
from ren_core.graph_memory import GraphMemoryService
from ren_core.models import AgentRole
from ren_core.permissions import PermissionEngine
from ren_core.config import PermissionSettings
from ren_core.tools import RenToolRouter
from ren_core.jobs import JobDirector
from ren_core.memory import MemoryStore
from ren_core.timers import TimerService
from ren_core.events import EventHub


@pytest.mark.asyncio
async def test_graph_plant_node_and_edge(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    service = GraphMemoryService(db, tmp_path / "data")
    await service.initialize()

    node1 = await service.plant_node("concept:ai_memory", "AI Memory", "concept", {"desc": "Shared memory"}, "presence")
    assert node1["id"] == "concept:ai_memory"
    assert node1["label"] == "AI Memory"

    node2 = await service.plant_node("concept:graphify", "Graphify", "concept", {"repo": "Graphify-Labs/graphify"}, "research")
    assert node2["id"] == "concept:graphify"

    edge = await service.plant_edge("concept:graphify", "concept:ai_memory", "IMPLEMENTS", 1.0, {"tested": True}, "operator")
    assert edge["relation"] == "IMPLEMENTS"
    assert edge["source_id"] == "concept:graphify"
    assert edge["target_id"] == "concept:ai_memory"

    status = await service.status()
    assert status["node_count"] == 2
    assert status["edge_count"] == 1


@pytest.mark.asyncio
async def test_graph_query_and_neighborhood(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    service = GraphMemoryService(db, tmp_path / "data")
    await service.initialize()

    await service.plant_node("topic:quantum", "Quantum Computing", "topic", {}, "research")
    await service.plant_node("topic:qubits", "Superconducting Qubits", "concept", {}, "research")
    await service.plant_node("topic:algorithms", "Shor Algorithm", "concept", {}, "research")

    await service.plant_edge("topic:quantum", "topic:qubits", "STUDIES", 1.0, {}, "research")
    await service.plant_edge("topic:quantum", "topic:algorithms", "USES", 1.0, {}, "research")

    # Query by keyword
    result = await service.query("Quantum", depth=1)
    assert result["total_nodes"] >= 3
    assert result["total_edges"] >= 2

    # Get neighborhood
    nbr = await service.get_neighborhood("topic:quantum", depth=1)
    assert nbr["found"] is True
    assert nbr["nodes_count"] == 3
    assert nbr["edges_count"] == 2


@pytest.mark.asyncio
async def test_graph_bundle_and_artifacts(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    service = GraphMemoryService(db, tmp_path / "data")
    await service.initialize()

    nodes = [
        {"id": "entity:alice", "label": "Alice", "node_type": "entity", "properties": {"role": "Engineer"}},
        {"id": "project:ren", "label": "Ren Companion", "node_type": "project", "properties": {"status": "active"}},
    ]
    edges = [
        {"source_id": "entity:alice", "target_id": "project:ren", "relation": "LEADS", "weight": 1.0}
    ]

    bundle_res = await service.plant_bundle(nodes, edges, source_role="memory")
    assert bundle_res["planted_nodes_count"] == 2
    assert bundle_res["planted_edges_count"] == 1

    artifacts = await service.export_artifacts()
    assert artifacts["json"].exists()
    assert artifacts["html"].exists()
    assert artifacts["report"].exists()

    json_data = json.loads(artifacts["json"].read_text(encoding="utf-8"))
    assert len(json_data["nodes"]) >= 2
    assert len(json_data["edges"]) >= 1

    html_content = artifacts["html"].read_text(encoding="utf-8")
    assert "Ren Graphify Shared Memory" in html_content

    report_content = artifacts["report"].read_text(encoding="utf-8")
    assert "Graphify Shared Knowledge Graph Report" in report_content


@pytest.mark.asyncio
async def test_graph_lessons_reflection(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    service = GraphMemoryService(db, tmp_path / "data")
    await service.initialize()

    l1 = await service.record_lesson(
        topic="sqlite_wal",
        outcome="useful",
        note="Setting WAL mode once avoids database locked errors.",
        source_role="operator",
    )
    assert l1["outcome"] == "useful"

    l2 = await service.record_lesson(
        topic="infinite_loop",
        outcome="dead_end",
        note="Calling unmonitored recursive subprocesses causes hung tasks.",
        source_role="operator",
    )
    assert l2["outcome"] == "dead_end"

    l3 = await service.record_lesson(
        topic="pip_caching",
        outcome="corrected",
        note="Use --no-cache-dir on low disk spaces.",
        source_role="operator",
    )
    assert l3["outcome"] == "corrected"

    # Query lessons
    lessons_all = await service.query_lessons()
    assert len(lessons_all) == 3

    dead_ends = await service.query_lessons(outcome="dead_end")
    assert len(dead_ends) == 1
    assert dead_ends[0]["topic"] == "infinite_loop"

    # Verify LESSONS.md
    lessons_file = tmp_path / "data" / "graph" / "LESSONS.md"
    assert lessons_file.exists()
    md_content = lessons_file.read_text(encoding="utf-8")
    assert "## Useful Practices & Verified Approaches" in md_content
    assert "## Known Dead Ends & Pitfalls to Avoid" in md_content
    assert "sqlite_wal" in md_content
    assert "infinite_loop" in md_content


@pytest.mark.asyncio
async def test_graph_code_extraction(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    service = GraphMemoryService(db, tmp_path / "data")
    await service.initialize()

    # Create dummy python file
    code_dir = tmp_path / "code"
    code_dir.mkdir()
    sample_file = code_dir / "service.py"
    sample_file.write_text(
        '''class VoiceEngine:
    def speak(self, text):
        pass

def helper():
    return True
''',
        encoding="utf-8",
    )

    extract_res = await service.extract_codebase(code_dir)
    assert extract_res["nodes_extracted"] >= 3
    assert extract_res["edges_extracted"] >= 2

    status = await service.status()
    assert status["node_count"] >= 3


@pytest.mark.asyncio
async def test_tools_graph_and_install_integration(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    memory = MemoryStore(db)
    events = EventHub()
    jobs = JobDirector(db, events)
    timers = TimerService(db, events)
    perms = PermissionEngine(PermissionSettings(full_control=True))
    graph = GraphMemoryService(db, tmp_path / "data")
    await graph.initialize()

    # Fake runner for capabilities
    commands = []
    async def fake_runner(cmd: list[str], timeout: int):
        commands.append(cmd)
        return {"returncode": 0, "output": "Successfully installed fake-pkg"}

    capabilities = CapabilityService(
        tmp_path,
        executable_lookup=lambda name: "C:/tools/uv.exe" if "uv" in name else None,
        runner=fake_runner,
    )

    router = RenToolRouter(
        jobs=jobs,
        memory=memory,
        timers=timers,
        events=events,
        permissions=perms,
        browser_profile_dir=tmp_path / "browser",
        capabilities=capabilities,
        graph=graph,
    )

    # 1. Test ren.graph.plant
    plant_res = await router.call_tool(
        AgentRole.OPERATOR,
        "ren.graph.plant",
        {"label": "FastAPI", "node_type": "concept", "properties": {"speed": "high"}},
    )
    assert not plant_res.get("isError")
    content = json.loads(plant_res["content"][0]["text"])
    assert content["ok"] is True
    assert content["node"]["label"] == "FastAPI"

    # 2. Test ren.graph.query
    query_res = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.graph.query",
        {"query": "FastAPI"},
    )
    assert not query_res.get("isError")
    q_content = json.loads(query_res["content"][0]["text"])
    assert q_content["total_nodes"] >= 1

    # 3. Test ren.graph.lessons
    rec_res = await router.call_tool(
        AgentRole.OPERATOR,
        "ren.graph.lessons",
        {"action": "record", "topic": "async_locks", "outcome": "useful", "note": "Use asyncio.Lock for DB writes"},
    )
    assert not rec_res.get("isError")

    # 4. Test ren.system.install
    install_res = await router.call_tool(
        AgentRole.OPERATOR,
        "ren.system.install",
        {"package": "fake-pkg", "ecosystem": "python"},
    )
    assert not install_res.get("isError")
    inst_content = json.loads(install_res["content"][0]["text"])
    assert inst_content["ok"] is True
    assert commands

    # 5. Test ren.context.query includes graph
    ctx_res = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.context.query",
        {"query": "FastAPI", "source": "auto"},
    )
    assert not ctx_res.get("isError")
    ctx_content = json.loads(ctx_res["content"][0]["text"])
    assert "graph" in ctx_content["providers"]
    assert ctx_content["providers"]["graph"]["total_nodes"] >= 1
