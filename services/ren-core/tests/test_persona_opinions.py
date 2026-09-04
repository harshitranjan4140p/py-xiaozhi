from pathlib import Path
import pytest

from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.jobs import JobDirector
from ren_core.memory import MemoryStore
from ren_core.models import AgentRole
from ren_core.permissions import PermissionEngine, PermissionSettings
from ren_core.persona import PersonaService, PERSONA_SEED_OPINIONS
from ren_core.timers import TimerService
from ren_core.tools import RenToolRouter


@pytest.mark.asyncio
async def test_persona_seeding_and_topic_matching(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    memory = MemoryStore(db)
    persona = PersonaService(db, "Asia/Kolkata")
    await persona.initialize()

    # Verify seed count
    assert len(PERSONA_SEED_OPINIONS) >= 45
    inserted = await persona.ensure_persona_seed(memory)
    assert inserted == len(PERSONA_SEED_OPINIONS)

    # Idempotent re-seed
    reinserted = await persona.ensure_persona_seed(memory)
    assert reinserted == 0

    # Test topic-aware matching for "chai"
    block_chai = await persona.persona_block(memory, query="do you like chai or tea?")
    assert block_chai["mood"]["label"] in {"focused", "mellow", "content", "cheerful", "sleepy", "down", "irritated"}
    chai_opinions = [op["key"] for op in block_chai["opinions"]]
    assert "persona.opinion.beverage" in chai_opinions

    # Test topic-aware matching for "mechanical keyboard"
    block_kb = await persona.persona_block(memory, query="what keyboard switch should I buy?")
    kb_opinions = [op["key"] for op in block_kb["opinions"]]
    assert "persona.opinion.keyboard_tools" in kb_opinions

    # Test search_opinions
    searched = await persona.search_opinions(memory, query="rust python", limit=5)
    assert any("languages" in op["key"] or "code_style" in op["key"] for op in searched)

    # Test status
    status = await persona.status(memory)
    assert status["total_opinions"] == len(PERSONA_SEED_OPINIONS)
    assert "mood" in status
    assert len(status["sample_opinions"]) > 0


@pytest.mark.asyncio
async def test_persona_tools_routing(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    events = EventHub()
    memory = MemoryStore(db)
    jobs = JobDirector(db, events)
    timers = TimerService(db, events)
    permissions = PermissionEngine(PermissionSettings(full_control=True))
    persona = PersonaService(db, "Asia/Kolkata")
    await persona.initialize()
    await persona.ensure_persona_seed(memory)

    router = RenToolRouter(
        jobs=jobs,
        memory=memory,
        timers=timers,
        events=events,
        permissions=permissions,
        browser_profile_dir=tmp_path / "browser",
        persona=persona,
    )

    tools = await router.list_tools(AgentRole.PRESENCE)
    tool_names = {t["name"] for t in tools}
    assert "ren.persona.status" in tool_names
    assert "ren.persona.opinion.query" in tool_names
    assert "ren.persona.opinion.form" in tool_names
    assert "ren.persona.opinion.resolve" in tool_names
    assert "ren.runtime.performance" in tool_names

    # Call ren.persona.status
    status_result = await router.call_tool(AgentRole.PRESENCE, "ren.persona.status", {})
    assert not status_result.get("isError")

    # Call ren.persona.opinion.query
    query_result = await router.call_tool(
        AgentRole.PRESENCE, "ren.persona.opinion.query", {"query": "git commits"}
    )
    assert not query_result.get("isError")
    assert "git_hygiene" in query_result["content"][0]["text"]

    # Call ren.persona.opinion.form
    form_result = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.persona.opinion.form",
        {
            "key": "distributed_systems",
            "title": "Ren prefers deterministic state machines",
            "content": "Deterministic state machines with replayable event logs make distributed bugs reproducible.",
            "evidence": ["Tested in live multi-agent sync benchmark."],
        },
    )
    assert not form_result.get("isError")
    assert "persona.opinion.distributed_systems" in form_result["content"][0]["text"]

    # Check that the new opinion can now be queried
    new_query = await router.call_tool(
        AgentRole.PRESENCE, "ren.persona.opinion.query", {"query": "deterministic state"}
    )
    assert "distributed_systems" in new_query["content"][0]["text"]

    resolved = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.persona.opinion.resolve",
        {"query": "deterministic state machines"},
    )
    assert '"state": "existing"' in resolved["content"][0]["text"]

    await router.prefetch_context(AgentRole.PRESENCE, "deterministic state machines")
    context = await router.call_tool(
        AgentRole.PRESENCE,
        "ren.context.query",
        {"query": "deterministic state machines"},
    )
    assert '"cache_hit": true' in context["content"][0]["text"]
