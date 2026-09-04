from pathlib import Path

import pytest

from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.memory import MemoryStore
from ren_core.memory_curator import MemoryCurator
from ren_core.models import MemoryCreate, MemoryKind, MemoryTier


@pytest.mark.asyncio
async def test_curator_claim_is_durable_and_completion_updates_briefing(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    memory = MemoryStore(database)
    await memory.start_session()
    curator = MemoryCurator(
        database, memory, EventHub(), tmp_path / "memory" / "briefing.md"
    )
    exchange = await memory.record_exchange(
        "My project is called Aurora.", "Understood."
    )
    inbox_id = await curator.enqueue(
        exchange, event_type="presence_exchange", source_role="presence"
    )

    claim = await curator.claim()
    assert claim["state"] == "claimed"
    assert claim["items"][0]["inbox_id"] == inbox_id
    assert "Aurora" in claim["items"][0]["memory"]["content"]
    assert (await curator.claim())["items"][0]["inbox_id"] == inbox_id

    await memory.remember(
        MemoryCreate(
            kind=MemoryKind.SEMANTIC,
            tier=MemoryTier.LONG,
            title="Current project",
            content="The user's current project is Aurora.",
            confirmed=True,
            importance=0.9,
        ),
        actor="memory",
        subject="project:aurora",
        memory_key="project.name",
        evidence=["User said: My project is called Aurora."],
    )
    completed = await curator.complete([str(inbox_id)], "Saved one project fact")
    assert completed["completed"] == 1
    briefing = await curator.briefing()
    assert briefing["source_of_truth"] == "ren.db"
    assert "Aurora" in briefing["content"]


@pytest.mark.asyncio
async def test_curator_retries_then_quarantines_failed_work(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    memory = MemoryStore(database)
    await memory.start_session()
    curator = MemoryCurator(
        database, memory, EventHub(), tmp_path / "memory" / "briefing.md"
    )
    exchange = await memory.record_exchange("Remember that I prefer teal.")
    inbox_id = await curator.enqueue(
        exchange, event_type="presence_exchange", source_role="presence"
    )

    for attempt in range(3):
        claim = await curator.claim()
        assert claim["items"][0]["attempt"] == attempt + 1
        await curator.fail([str(inbox_id)], "temporary curator failure")

    status = await curator.status()
    assert status["counts"]["failed"] == 1
    assert status["needs_attention"] is True
    assert (await curator.claim())["state"] == "idle"


@pytest.mark.asyncio
async def test_curator_default_batch_claims_eight_items(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    memory = MemoryStore(database)
    await memory.start_session()
    curator = MemoryCurator(
        database, memory, EventHub(), tmp_path / "memory" / "briefing.md"
    )
    for index in range(9):
        exchange = await memory.record_exchange(f"Conversation item {index}")
        await curator.enqueue(
            exchange, event_type="presence_exchange", source_role="presence"
        )

    claim = await curator.claim()

    assert len(claim["items"]) == 8
    assert (await curator.status())["batch_size"] == 8


@pytest.mark.asyncio
async def test_curator_skips_forgotten_sources_without_blocking_queue(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    memory = MemoryStore(database)
    await memory.start_session()
    curator = MemoryCurator(
        database, memory, EventHub(), tmp_path / "memory" / "briefing.md"
    )
    forgotten = await memory.record_exchange("Temporary item to remove")
    available = await memory.record_exchange("Keep this useful project update")
    forgotten_inbox = await curator.enqueue(
        forgotten, event_type="presence_exchange", source_role="presence"
    )
    available_inbox = await curator.enqueue(
        available, event_type="presence_exchange", source_role="presence"
    )
    assert forgotten is not None
    await memory.forget(forgotten.id, "user", reason="test cleanup")

    claim = await curator.claim()

    assert claim["state"] == "claimed"
    assert claim["skipped_ids"] == [forgotten_inbox]
    assert [item["inbox_id"] for item in claim["items"]] == [available_inbox]
    skipped_row = await database.fetch_one(
        "SELECT state, curator_note FROM memory_inbox WHERE id = ?",
        (forgotten_inbox,),
    )
    assert skipped_row is not None and skipped_row["state"] == "completed"
    assert "safely skipped" in skipped_row["curator_note"]
