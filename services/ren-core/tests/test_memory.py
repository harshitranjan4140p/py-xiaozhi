import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ren_core.database import Database
from ren_core.memory import MemoryStore
from ren_core.models import MemoryCreate, MemoryKind, MemoryTier


@pytest.mark.asyncio
async def test_memory_lifecycle_and_fts(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    memory = await store.add(
        MemoryCreate(
            kind=MemoryKind.RELATIONSHIP,
            title="Tea preference",
            content="The user prefers masala chai without extra sugar.",
            source="test",
            tags=["drink", "preference"],
            confirmed=True,
        ),
        actor="test",
    )
    matches = await store.search("masala sugar")
    assert [item.id for item in matches] == [memory.id]
    updated = await store.update(memory.id, {"content": "The user prefers green tea."}, "test")
    assert updated and updated.content.endswith("green tea.")
    history = await store.history(memory.id)
    assert [revision["action"] for revision in history] == ["created", "updated"]
    assert history[0]["snapshot"]["content"].endswith("extra sugar.")
    assert history[1]["snapshot"]["content"].endswith("green tea.")
    assert not await store.search("masala")
    assert await store.search("green")
    assert await store.forget(memory.id, "test")
    assert not await store.search("green")


@pytest.mark.asyncio
async def test_unconfirmed_memory_is_not_in_agent_context(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    await store.add(
        MemoryCreate(kind=MemoryKind.SEMANTIC, title="Proposed", content="Unconfirmed fact"),
        actor="test",
    )
    assert not (await store.context("unconfirmed"))["memories"]
    assert len(await store.search("unconfirmed", include_unconfirmed=True)) == 1


@pytest.mark.asyncio
async def test_default_tiers_and_confirmed_long_term_protection(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)

    profile = await store.add(
        MemoryCreate(
            kind=MemoryKind.RELATIONSHIP,
            title="Locale",
            content="The user lives in India and prefers Indian storefronts.",
            confirmed=True,
        ),
        actor="test",
    )
    episode = await store.add(
        MemoryCreate(
            kind=MemoryKind.EPISODIC,
            title="Research",
            content="Ren researched adaptive web extraction.",
            confirmed=True,
        ),
        actor="test",
    )

    assert profile.tier == MemoryTier.LONG
    assert profile.protected is True
    assert profile.expires_at is None
    assert episode.tier == MemoryTier.MEDIUM
    assert episode.protected is False
    unchanged = await store.update(
        profile.id,
        {"content": "Autonomous overwrite"},
        "maintenance",
        automatic=True,
    )
    assert unchanged and "India" in unchanged.content
    assert await store.forget(profile.id, "maintenance", automatic=True) is False
    assert (await store.get(profile.id)).status == "active"  # type: ignore[union-attr]
    assert await store.forget(profile.id, "user") is True


@pytest.mark.asyncio
async def test_balanced_context_recalls_all_three_tiers_and_tracks_access(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    session_id = await store.start_session(session_id="session-one")
    anchor = await store.add(
        MemoryCreate(
            kind=MemoryKind.CORE,
            title="Home locale",
            content="Ren is an India-based personal companion.",
            confirmed=True,
        ),
        actor="test",
    )
    episode = await store.add(
        MemoryCreate(
            kind=MemoryKind.EPISODIC,
            tier=MemoryTier.MEDIUM,
            title="Aurora milestone",
            content="The Aurora project reached its research milestone yesterday.",
            confirmed=True,
        ),
        actor="test",
    )
    short = await store.record_exchange(
        "Please continue the Aurora project.", "I will continue it now."
    )

    context = await store.context("Aurora", limit=6)
    returned = {item["id"]: item for item in context["memories"]}
    assert context["session_id"] == session_id
    assert context["memory_model"] == "structured-three-tier-v3"
    assert anchor.id in returned
    assert episode.id in returned
    assert short and short.id in returned
    assert {item["tier"] for item in returned.values()} == {"short", "medium", "long"}
    assert (await store.get(short.id)).access_count == 1
    assert context["views"]["profile"] == [anchor.id]
    assert context["context_budget"]["used_chars"] <= 12000

    # The rows remain queryable after recreating the store, which models a restart.
    restarted_store = MemoryStore(database)
    assert short.id in {
        memory.id for memory in await restarted_store.search("Aurora", limit=10)
    }


@pytest.mark.asyncio
async def test_session_summary_promotes_context_without_deleting_turns(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    await store.start_session(session_id="session-summary-test")
    turn = await store.record_exchange("We chose a blue avatar.", "I will remember that.")
    result = await store.end_session(summary="The user finalized a blue avatar.")

    assert result["closed"] is True
    assert result["summary_memory_id"]
    summary = await store.get(result["summary_memory_id"])
    assert summary and summary.tier == MemoryTier.MEDIUM
    assert summary.session_id == "session-summary-test"
    assert turn and (await store.get(turn.id)).status == "active"  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_session_without_summary_gets_bounded_transcript_archive(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    await store.start_session(session_id="deterministic-archive")
    exchanges = [
        await store.record_exchange(f"Turn {index}: " + character * 5000)
        for index, character in enumerate(("A", "B", "C"), start=1)
    ]

    result = await store.end_session()
    assert result["summary_mode"] == "transcript"
    archive = await store.get(result["summary_memory_id"])
    assert archive and archive.tier == MemoryTier.MEDIUM
    assert archive.confirmed is True
    assert archive.source == "session-transcript"
    assert len(archive.content) <= 12000
    assert "middle of transcript omitted" in archive.content
    source_ids = [memory.id for memory in exchanges if memory]
    assert archive.metadata["source_memory_ids"] == source_ids
    assert archive.metadata["source_count"] == 3
    assert archive.metadata["truncated"] is True
    for source_id in source_ids:
        original = await store.get(source_id)
        assert original and original.status == "active"


@pytest.mark.asyncio
async def test_sensitive_exchange_is_not_persisted(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)

    assert await store.record_exchange("My password: hunter-two") is None
    assert await store.export() == []
    audit = await database.fetch_one(
        "SELECT action, detail_json FROM audit_log ORDER BY id DESC LIMIT 1"
    )
    assert audit and audit["action"] == "memory.exchange_skipped"
    assert "hunter-two" not in audit["detail_json"]


@pytest.mark.asyncio
async def test_explicit_conversation_learning_is_durable_and_reinforced(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    await store.start_session(session_id="growth")

    await store.record_exchange("Call me Flip.", "Got it.")
    await store.record_exchange("Call me Flip.", "Of course.")
    profile = await store.profile(limit=20)
    learned = [
        memory for memory in profile["memories"]
        if memory["metadata"].get("memory_key") == "identity.preferred_name"
    ]

    assert len(learned) == 1
    assert learned[0]["content"] == "Flip"
    assert learned[0]["tier"] == MemoryTier.LONG.value
    assert learned[0]["protected"] is True
    assert learned[0]["importance"] > 0.95
    assert [item["action"] for item in await store.history(learned[0]["id"])] == [
        "created",
        "reinforced",
    ]
    stats = await store.statistics()
    assert stats["growth"]["active_learned_memories"] == 1
    assert stats["growth"]["self_modifying_code"] is False


@pytest.mark.asyncio
async def test_explicit_project_work_is_learned_without_desktop_history(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    await store.start_session(session_id="project-awareness")

    await store.record_exchange(
        "I'm building EV from Spider-Man: Brand New Day.",
        "I understand the project.",
    )
    matches = await store.search("Brand New Day", limit=10)
    learned = [item for item in matches if "project-state" in item.tags]

    assert len(learned) == 1
    assert learned[0].tier == MemoryTier.MEDIUM
    assert learned[0].content == "I'm building EV from Spider-Man: Brand New Day."
    assert str(learned[0].metadata["memory_key"]).startswith(
        "learned.project-state."
    )
    assert "desktop" not in learned[0].tags


@pytest.mark.asyncio
async def test_reported_task_outcomes_remain_unconfirmed_and_reversible(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)

    outcome = await store.record_task_outcome(
        job_id="job-1",
        goal="Open Notepad and write the research summary",
        state="completed",
        progress="Notepad text was observed through UI Automation",
        result={"window": "Untitled - Notepad", "characters": 240},
    )

    assert outcome and outcome.kind == MemoryKind.OPERATIONAL
    assert outcome.tier == MemoryTier.MEDIUM
    assert outcome.metadata["job_id"] == "job-1"
    assert outcome.confirmed is False
    assert outcome.confidence < 1.0
    assert outcome.metadata["verification_status"] == "unverified"
    assert await store.search("Notepad research summary") == []
    assert [memory.id for memory in await store.search("Notepad research summary", include_unconfirmed=True)] == [
        outcome.id
    ]
    assert await store.forget(outcome.id, "user") is True
    assert (await store.get(outcome.id)).status == "forgotten"  # type: ignore[union-attr]


@pytest.mark.asyncio
async def test_expiry_and_consolidation_are_soft_and_auditable(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    await store.start_session(session_id="maintenance")
    expired_short = await store.add(
        MemoryCreate(
            kind=MemoryKind.EPISODIC,
            tier=MemoryTier.SHORT,
            title="Old turn",
            content="This short-term turn has expired.",
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
            confirmed=True,
        ),
        actor="test",
    )
    first = await store.add(
        MemoryCreate(
            kind=MemoryKind.EPISODIC,
            tier=MemoryTier.SHORT,
            title="Repeated preference",
            content="The user prefers dark mode.",
            importance=0.8,
            confirmed=True,
        ),
        actor="test",
    )
    duplicate = await store.add(
        MemoryCreate(
            kind=MemoryKind.EPISODIC,
            tier=MemoryTier.SHORT,
            title="Repeated preference",
            content="The user prefers dark mode.",
            importance=0.75,
            confirmed=True,
        ),
        actor="test",
    )
    await store.context("dark mode", limit=6)
    await store.context("dark mode", limit=6)

    plan = await store.consolidate(actor="operator", dry_run=True)
    assert any(action["action"] == "consolidate_duplicate" for action in plan["actions"])
    before_states = []
    for memory_id in (first.id, duplicate.id):
        memory = await store.get(memory_id)
        before_states.append(memory.status if memory else None)
    assert before_states == ["active", "active"]

    result = await store.consolidate(actor="operator", dry_run=False)
    expired_record = await store.get(expired_short.id)
    assert expired_record and expired_record.status == "expired"
    updated_memories = [await store.get(memory_id) for memory_id in (first.id, duplicate.id)]
    states = {memory.status for memory in updated_memories if memory}
    assert states == {"active", "consolidated"}
    active = next(memory for memory in updated_memories if memory and memory.status == "active")
    assert active.tier == MemoryTier.MEDIUM
    assert result["physical_deletions"] == 0
    assert len(await store.export()) == 3


@pytest.mark.asyncio
async def test_confirmed_long_duplicates_are_never_auto_consolidated(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    records = [
        await store.add(
            MemoryCreate(
                kind=MemoryKind.RELATIONSHIP,
                title="Durable profile",
                content="The user prefers concise replies.",
                confirmed=True,
            ),
            actor="test",
        )
        for _ in range(2)
    ]

    report = await store.consolidate(actor="operator", dry_run=False)
    assert not report["actions"]
    states = []
    for record in records:
        memory = await store.get(record.id)
        states.append(memory.status if memory else None)
    assert states == ["active", "active"]


@pytest.mark.asyncio
async def test_important_recalled_episode_can_be_promoted_safely(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    episode = await store.add(
        MemoryCreate(
            kind=MemoryKind.EPISODIC,
            tier=MemoryTier.MEDIUM,
            title="Durable decision",
            content="The user selected Amazon India as the default storefront.",
            importance=0.9,
            confirmed=True,
        ),
        actor="test",
    )
    await database.execute(
        "UPDATE memories SET access_count = 3 WHERE id = ?", (episode.id,)
    )

    report = await store.consolidate(actor="operator", dry_run=False)
    assert any(
        action["action"] == "promote" and action["memory_id"] == episode.id
        for action in report["actions"]
    )
    promoted = await store.get(episode.id)
    assert promoted and promoted.tier == MemoryTier.LONG
    assert promoted.protected is True

    proposed = await store.add(
        MemoryCreate(
            kind=MemoryKind.SEMANTIC,
            tier=MemoryTier.MEDIUM,
            title="Unverified",
            content="An unverified claim.",
            confirmed=False,
        ),
        actor="test",
    )
    with pytest.raises(ValueError, match="unconfirmed"):
        await store.promote(
            proposed.id, MemoryTier.LONG, actor="operator", automatic=True
        )


@pytest.mark.asyncio
async def test_memory_slots_supersede_contradictions_without_losing_history(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    original = await store.remember(
        MemoryCreate(
            kind=MemoryKind.RELATIONSHIP,
            title="Preferred tea",
            content="The user prefers masala chai.",
            confirmed=True,
        ),
        actor="presence",
        subject="user",
        memory_key="preferences.tea",
        evidence=["User stated this directly."],
    )
    replacement = await store.remember(
        MemoryCreate(
            kind=MemoryKind.RELATIONSHIP,
            title="Preferred tea",
            content="The user now prefers green tea.",
            confirmed=True,
        ),
        actor="presence",
        subject="user",
        memory_key="preferences.tea",
        evidence=["User corrected the earlier preference."],
    )

    assert (await store.get(original.id)).status == "superseded"  # type: ignore[union-attr]
    assert replacement.supersedes_id == original.id
    assert not await store.search("masala")
    assert [memory.id for memory in await store.search("green tea")] == [replacement.id]
    lineage = await store.lineage(replacement.id)
    assert lineage[0]["relation"] == "supersedes"
    assert len(await store.history(original.id)) == 2


@pytest.mark.asyncio
async def test_repeated_memory_reinforces_one_record(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    create = MemoryCreate(
        kind=MemoryKind.SEMANTIC,
        title="Amazon locale",
        content="Use Amazon.in by default.",
        confirmed=True,
        importance=0.7,
    )
    first = await store.remember(
        create, actor="presence", memory_key="defaults.amazon", evidence=["first"]
    )
    second = await store.remember(
        create, actor="presence", memory_key="defaults.amazon", evidence=["repeated"]
    )

    assert first.id == second.id
    assert second.importance > first.importance
    assert second.metadata["evidence"] == ["first", "repeated"]
    assert [item["action"] for item in await store.history(first.id)] == [
        "created",
        "reinforced",
    ]


@pytest.mark.asyncio
async def test_feedback_correction_and_restore_are_reversible(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    original = await store.remember(
        MemoryCreate(
            kind=MemoryKind.RELATIONSHIP,
            title="Favorite color",
            content="The user's favorite color is blue.",
            confirmed=True,
        ),
        actor="presence",
        memory_key="preferences.color",
    )
    result = await store.feedback(
        original.id,
        helpful=False,
        actor="presence",
        note="The user explicitly corrected this.",
        correction="The user's favorite color is violet.",
    )
    corrected = await store.get(result["corrected_memory_id"])
    assert corrected and corrected.content.endswith("violet.")
    assert (await store.get(original.id)).status == "superseded"  # type: ignore[union-attr]

    original_revision = (await store.history(original.id))[0]["revision_id"]
    restored = await store.restore(
        original.id, original_revision, actor="user", reason="Undo correction"
    )
    assert restored.status == "active"
    assert restored.content.endswith("blue.")
    assert (await store.get(corrected.id)).status == "superseded"  # type: ignore[union-attr]
    assert (await store.history(original.id))[-1]["action"] == "restored"


@pytest.mark.asyncio
async def test_context_is_bounded_and_exposes_structured_views(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    store = MemoryStore(database)
    for index, kind in enumerate(
        (MemoryKind.CORE, MemoryKind.SEMANTIC, MemoryKind.OPERATIONAL, MemoryKind.COMMITMENT)
    ):
        await store.add(
            MemoryCreate(
                kind=kind,
                title=f"Aurora {kind.value}",
                content=(f"Aurora {kind.value} detail " * 300),
                confirmed=True,
                tier=MemoryTier.LONG,
            ),
            actor="test",
        )
    context = await store.context("Aurora detail", limit=8, max_chars=2400)
    assert sum(len(item["content"]) for item in context["memories"]) <= 2400
    assert context["context_budget"]["used_chars"] <= 2400
    assert {item["scope"] for item in context["memories"]} >= {
        "profile",
        "knowledge",
        "procedure",
        "commitment",
    }
    assert all(item["content_truncated"] for item in context["memories"])


@pytest.mark.asyncio
async def test_legacy_database_is_migrated_without_losing_memory(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    now = datetime.now(UTC).isoformat()
    with sqlite3.connect(path) as db:
        db.executescript(
            """
            CREATE TABLE memories (
                id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                source TEXT NOT NULL,
                confidence REAL NOT NULL,
                sensitivity INTEGER NOT NULL,
                tags_json TEXT NOT NULL,
                status TEXT NOT NULL,
                confirmed INTEGER NOT NULL,
                expires_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE VIRTUAL TABLE memories_fts USING fts5(
                memory_id UNINDEXED, title, content, tags, tokenize='unicode61'
            );
            """
        )
        db.execute(
            """
            INSERT INTO memories VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "legacy-memory",
                "relationship",
                "Legacy preference",
                "The user prefers Amazon India.",
                "legacy",
                0.9,
                0,
                '["shopping"]',
                "active",
                1,
                None,
                now,
                now,
            ),
        )

    database = Database(path)
    await database.initialize()
    store = MemoryStore(database)
    migrated = await store.get("legacy-memory")
    assert migrated and migrated.tier == MemoryTier.LONG
    assert migrated.protected is True
    assert [item.id for item in await store.search("Amazon India")] == ["legacy-memory"]
    history = await store.history("legacy-memory")
    assert [revision["action"] for revision in history] == ["migration-baseline"]
    assert history[0]["snapshot"]["content"] == "The user prefers Amazon India."
