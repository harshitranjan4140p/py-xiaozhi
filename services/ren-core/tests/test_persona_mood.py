from __future__ import annotations

from pathlib import Path

import pytest

from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.memory import MemoryStore
from ren_core.persona import (
    PERSONA_OPINION_TAG,
    PERSONA_SEED_OPINIONS,
    PersonaService,
)


@pytest.fixture
async def persona_store(tmp_path: Path) -> tuple[PersonaService, MemoryStore]:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    memory = MemoryStore(database)
    persona = PersonaService(database, "Asia/Kolkata")
    await persona.initialize()
    return persona, memory


@pytest.mark.asyncio
async def test_persona_seed_is_idempotent_and_tagged(
    persona_store: tuple[PersonaService, MemoryStore],
) -> None:
    persona, memory = persona_store
    inserted = await persona.ensure_persona_seed(memory)
    assert inserted == len(PERSONA_SEED_OPINIONS)

    seeded = await memory.search("", tags=[PERSONA_OPINION_TAG], limit=100)
    assert len(seeded) == len(PERSONA_SEED_OPINIONS)
    assert all(
        str((record.metadata or {}).get("memory_key", "")).startswith("persona.opinion.")
        for record in seeded
    )

    again = await persona.ensure_persona_seed(memory)
    assert again == 0
    still = await memory.search("", tags=[PERSONA_OPINION_TAG], limit=100)
    assert len(still) == len(PERSONA_SEED_OPINIONS)


@pytest.mark.asyncio
async def test_mood_events_move_and_clamp_within_bounds(
    persona_store: tuple[PersonaService, MemoryStore],
) -> None:
    persona, _ = persona_store
    initial = await persona.current()
    assert -0.6 <= initial["valence"] <= 0.6
    assert 0.05 <= initial["energy"] <= 1.0

    for _ in range(12):
        await persona.apply_event("job_completed")
    cheerful = await persona.current()
    assert cheerful["valence"] > initial["valence"]
    assert cheerful["valence"] <= 0.6

    for _ in range(20):
        await persona.apply_event("job_failed")
    unhappy = await persona.current()
    assert unhappy["valence"] < cheerful["valence"]
    assert unhappy["valence"] >= -0.6

    row = await persona.db.fetch_one("SELECT * FROM mood_state WHERE id = 1")
    assert row is not None
    assert row["label"] in {"cheerful", "content", "irritated", "down", "focused", "mellow", "sleepy"}


@pytest.mark.asyncio
async def test_mood_decays_toward_baseline(
    persona_store: tuple[PersonaService, MemoryStore],
) -> None:
    persona, _ = persona_store
    for _ in range(10):
        await persona.apply_event("job_completed")
    high = await persona.current()

    # Simulate elapsed time by rewinding the stored timestamp.
    from datetime import UTC, datetime, timedelta

    stale = (datetime.now(UTC) - timedelta(hours=12)).isoformat()
    await persona.db.execute(
        "UPDATE mood_state SET updated_at=? WHERE id=1", (stale,)
    )
    decayed = await persona.current()
    assert abs(decayed["valence"] - 0.10) < abs(high["valence"] - 0.10)
    assert abs(decayed["valence"] - 0.10) < 0.05


@pytest.mark.asyncio
async def test_persona_block_carries_mood_and_opinions(
    persona_store: tuple[PersonaService, MemoryStore],
) -> None:
    persona, memory = persona_store
    await persona.ensure_persona_seed(memory)
    block = await persona.persona_block(memory)
    assert set(block.keys()) == {"mood", "opinions", "guidance"}
    assert block["mood"]["label"]
    assert len(block["opinions"]) == 8
    assert all(item["key"].startswith("persona.opinion.") for item in block["opinions"])
    assert "disagree" in block["guidance"].lower()


@pytest.mark.asyncio
async def test_memory_search_filters_by_tags(
    persona_store: tuple[PersonaService, MemoryStore],
) -> None:
    persona, memory = persona_store
    await persona.ensure_persona_seed(memory)
    from ren_core.models import MemoryCreate, MemoryKind, MemoryTier

    await memory.remember(
        MemoryCreate(
            kind=MemoryKind.SEMANTIC,
            tier=MemoryTier.LONG,
            title="User's favorite tea",
            content="User prefers masala chai.",
            tags=["preference", "tea"],
        ),
        actor="test",
        subject="user",
        memory_key="user.favorite_tea",
    )
    matching = await memory.search("", tags=[PERSONA_OPINION_TAG], limit=100)
    assert all(PERSONA_OPINION_TAG in record.tags for record in matching)
    assert not any(PERSONA_OPINION_TAG not in record.tags for record in matching)
    assert len(matching) == len(PERSONA_SEED_OPINIONS)
