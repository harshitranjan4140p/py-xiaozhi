from pathlib import Path
from typing import Any

import pytest

from ren_core.config import ResearchSettings
from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.memory import MemoryStore
from ren_core.research_director import ResearchDirector


class CapturingProactive:
    def __init__(self) -> None:
        self.signals: list[Any] = []

    async def ingest(self, signal: Any) -> dict[str, Any]:
        self.signals.append(signal)
        return {"source": signal.source, "title": signal.title}


@pytest.mark.asyncio
async def test_research_mission_is_durable_scored_and_available_to_context(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    memory = MemoryStore(database)
    await memory.start_session()
    await memory.record_exchange(
        "I love reliable robotics and agent memory systems.",
        "I will keep that direction in mind.",
    )
    proactive = CapturingProactive()
    director = ResearchDirector(
        database,
        memory,
        EventHub(),
        proactive,  # type: ignore[arg-type]
        ResearchSettings(topics=(), notification_threshold=0.8),
        tmp_path / "research" / "briefing.md",
    )
    topic = await director.add_topic(
        "Reliable long-term memory for proactive assistants",
        name="Agent memory",
        cadence_minutes=60,
    )
    mission = await director.schedule_due()
    assert mission is not None
    assert mission["topic_id"] == topic["id"]

    claim = await director.claim()
    assert claim["state"] == "claimed"
    assert claim["mission"]["id"] == mission["id"]
    assert claim["interest_profile"]["stable_interests"]
    assert "robotics" in claim["interest_profile"]["recent_user_topics"][0]["topic_excerpt"]
    completed = await director.complete(
        mission["id"],
        title="Versioned memory reduces silent corruption",
        summary=(
            "Two independent engineering sources describe revision history and "
            "explicit provenance as practical safeguards for durable agent memory."
        ),
        why_it_matters="Ren can retain useful context while keeping corrections inspectable.",
        position="Ren should prefer versioned memory with explicit provenance over opaque accumulation.",
        opinion_confidence=0.86,
        confidence=0.9,
        relevance=0.95,
        novelty=0.85,
        source_urls=[
            "https://example.com/versioned-memory",
            "https://example.org/provenance",
        ],
        evidence=[
            "The first source recommends versioned updates.",
            "The second source recommends explicit provenance.",
        ],
        tags=["agent-memory", "reliability"],
    )

    finding = completed["finding"]
    assert completed["duplicate"] is False
    assert finding["interest_score"] == pytest.approx(0.905)
    assert finding["opinion_confidence"] == pytest.approx(0.86)
    assert "prefer versioned memory" in finding["position"]
    assert len(finding["source_urls"]) == 2
    assert proactive.signals[0].source == "research"
    context = await director.context("memory reliability")
    assert context["items"][0]["id"] == finding["id"]
    assert "Versioned memory" in (await director.briefing())["content"]

    memories = await memory.search("Versioned memory", limit=5)
    research_memories = [m for m in memories if "research" in m.tags]
    assert len(research_memories) >= 1
    assert "Two independent engineering sources" in research_memories[0].content

    await director.add_topic("A second topic must not create a startup burst")
    assert await director.schedule_due() is not None


@pytest.mark.asyncio
async def test_research_requires_independent_public_sources(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    memory = MemoryStore(database)
    director = ResearchDirector(
        database,
        memory,
        EventHub(),
        CapturingProactive(),  # type: ignore[arg-type]
        ResearchSettings(topics=()),
        tmp_path / "briefing.md",
    )
    await director.add_topic("Safe agent tools")
    mission = await director.schedule_due()
    assert mission is not None
    await director.claim()

    with pytest.raises(ValueError, match="At least two"):
        await director.complete(
            mission["id"],
            title="Unverified tool idea",
            summary="This summary is long enough but does not have enough public evidence.",
            why_it_matters="It might affect the project.",
            position="Ren provisionally prefers more evidence before adopting this tool.",
            opinion_confidence=0.3,
            confidence=0.4,
            relevance=0.7,
            novelty=0.8,
            source_urls=["http://127.0.0.1/private", "https://example.com/only"],
        )


@pytest.mark.asyncio
async def test_opinion_gap_is_deduplicated_promoted_and_reported(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    memory = MemoryStore(database)
    director = ResearchDirector(
        database,
        memory,
        EventHub(),
        CapturingProactive(),  # type: ignore[arg-type]
        ResearchSettings(topics=(), notification_threshold=0.99),
        tmp_path / "briefing.md",
    )
    promoted: list[dict[str, Any]] = []
    notified: list[dict[str, Any]] = []

    async def record(finding: dict[str, Any]) -> None:
        promoted.append(finding)

    async def notify(finding: dict[str, Any]) -> bool:
        notified.append(finding)
        return True

    director.set_opinion_recorder(record)
    director.set_notifier(notify)
    first = await director.request_opinion("Whether local-first AI memory is preferable")
    duplicate = await director.request_opinion("Whether local-first AI memory is preferable")
    assert first["queued"] is True
    assert duplicate["deduplicated"] is True
    assert await director.list_topics() == []  # one-shot requests are not watch topics

    claim = await director.claim()
    mission = claim["mission"]
    assert mission["reason"] == "opinion-gap"
    result = await director.complete(
        mission["id"],
        title="Local-first memory preserves control",
        summary="Independent sources support local retention for user control while documenting the tradeoffs of synchronization and recovery.",
        why_it_matters="It determines Ren's memory architecture.",
        position="Ren prefers local-first memory with encrypted, explicit backups because control and inspectability outweigh synchronization convenience.",
        opinion_confidence=0.82,
        confidence=0.84,
        relevance=0.95,
        novelty=0.40,
        source_urls=["https://example.com/local-first", "https://example.org/privacy"],
        evidence=["One source documents local ownership.", "Another documents backup tradeoffs."],
        tags=["local-first", "memory"],
    )
    assert promoted == [result["finding"]]
    assert notified[0]["id"] == result["finding"]["id"]
    assert notified[0]["notification_reason"] == "opinion-gap"
