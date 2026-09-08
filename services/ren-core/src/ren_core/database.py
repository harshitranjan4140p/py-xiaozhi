from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._write_lock = asyncio.Lock()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        # True autocommit: the Python layer must not open its own implicit
        # transactions, otherwise explicit BEGIN IMMEDIATE batches (FTS repair,
        # multi-statement writes) fail with "cannot start a transaction within
        # a transaction".
        connection.isolation_level = None
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    async def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        await asyncio.to_thread(self._initialize_sync)

    def _initialize_sync(self) -> None:
        with self.connect() as db:
            # WAL is persistent database state. Setting it once at startup
            # avoids a locking pragma on every short-lived read connection.
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    goal TEXT NOT NULL,
                    constraints_json TEXT NOT NULL,
                    source TEXT NOT NULL,
                    priority INTEGER NOT NULL,
                    state TEXT NOT NULL,
                    progress TEXT NOT NULL DEFAULT '',
                    context_json TEXT NOT NULL DEFAULT '{}',
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS job_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS approvals (
                    id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    tool_name TEXT NOT NULL,
                    arguments_json TEXT NOT NULL,
                    permission_class TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    target_process TEXT,
                    target_window TEXT,
                    state TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    decided_at TEXT,
                    decided_by TEXT
                );

                CREATE TABLE IF NOT EXISTS timers (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    source TEXT NOT NULL,
                    state TEXT NOT NULL,
                    due_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    fired_at TEXT,
                    cancelled_at TEXT
                );

                CREATE INDEX IF NOT EXISTS timers_active_due
                ON timers(state, due_at);

                CREATE TABLE IF NOT EXISTS telegram_turns (
                    id TEXT PRIMARY KEY,
                    chat_id TEXT NOT NULL,
                    message_id INTEGER NOT NULL,
                    user_text TEXT NOT NULL,
                    reply_text TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    UNIQUE(chat_id, message_id)
                );

                CREATE INDEX IF NOT EXISTS telegram_turns_state_created
                ON telegram_turns(state, created_at);

                CREATE TABLE IF NOT EXISTS memories (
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

                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    memory_id UNINDEXED,
                    title,
                    content,
                    tags,
                    tokenize='unicode61'
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    subject TEXT,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS memory_sessions (
                    id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    closed_at TEXT,
                    summary TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS memory_revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    memory_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS memory_links (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_memory_id TEXT NOT NULL,
                    to_memory_id TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(from_memory_id, to_memory_id, relation)
                );

                CREATE TABLE IF NOT EXISTS memory_feedback (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    memory_id TEXT NOT NULL,
                    helpful INTEGER NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS memory_inbox (
                    id TEXT PRIMARY KEY,
                    source_memory_id TEXT NOT NULL UNIQUE,
                    source_role TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    notified_at TEXT,
                    claimed_at TEXT,
                    completed_at TEXT,
                    curator_note TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS signals (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    evidence_json TEXT NOT NULL DEFAULT '{}',
                    entity_keys_json TEXT NOT NULL DEFAULT '[]',
                    dedup_key TEXT NOT NULL DEFAULT '',
                    observed_at TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS signals_dedup
                ON signals(dedup_key) WHERE dedup_key != '';

                CREATE INDEX IF NOT EXISTS signals_recent
                ON signals(observed_at DESC);

                CREATE TABLE IF NOT EXISTS monitor_rules (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    keywords_json TEXT NOT NULL DEFAULT '[]',
                    minimum_severity TEXT NOT NULL DEFAULT 'medium',
                    action TEXT NOT NULL DEFAULT 'notify',
                    cooldown_seconds INTEGER NOT NULL DEFAULT 900,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_triggered_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS proactive_alerts (
                    id TEXT PRIMARY KEY,
                    rule_id TEXT,
                    signal_ids_json TEXT NOT NULL DEFAULT '[]',
                    fingerprint TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    state TEXT NOT NULL DEFAULT 'open',
                    created_at TEXT NOT NULL,
                    acknowledged_at TEXT
                );

                CREATE INDEX IF NOT EXISTS proactive_alerts_recent
                ON proactive_alerts(created_at DESC);

                CREATE INDEX IF NOT EXISTS proactive_alerts_fingerprint
                ON proactive_alerts(fingerprint, created_at DESC);

                CREATE TABLE IF NOT EXISTS user_profile_entries (
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    value TEXT NOT NULL,
                    aliases_json TEXT NOT NULL DEFAULT '[]',
                    confirmed INTEGER NOT NULL DEFAULT 1,
                    source TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    version INTEGER NOT NULL DEFAULT 1,
                    expires_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(category, key)
                );

                CREATE TABLE IF NOT EXISTS user_profile_revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    key TEXT NOT NULL,
                    action TEXT NOT NULL,
                    snapshot_json TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS speech_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    accepted INTEGER NOT NULL,
                    provider TEXT NOT NULL,
                    language TEXT NOT NULL,
                    confidence REAL,
                    latency_ms REAL,
                    normalized INTEGER NOT NULL DEFAULT 0,
                    wake_variant TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS speech_metrics_recent
                ON speech_metrics(created_at DESC);

                CREATE TABLE IF NOT EXISTS research_topics (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    query TEXT NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 50,
                    cadence_minutes INTEGER NOT NULL DEFAULT 120,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_queued_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS research_topics_query
                ON research_topics(query COLLATE NOCASE);

                CREATE TABLE IF NOT EXISTS research_missions (
                    id TEXT PRIMARY KEY,
                    topic_id TEXT NOT NULL REFERENCES research_topics(id),
                    query TEXT NOT NULL,
                    reason TEXT NOT NULL DEFAULT 'scheduled-watch',
                    state TEXT NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    notified_at TEXT,
                    claimed_at TEXT,
                    completed_at TEXT,
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS research_missions_state_created
                ON research_missions(state, created_at);

                CREATE TABLE IF NOT EXISTS research_findings (
                    id TEXT PRIMARY KEY,
                    mission_id TEXT NOT NULL REFERENCES research_missions(id),
                    topic_id TEXT NOT NULL REFERENCES research_topics(id),
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    why_it_matters TEXT NOT NULL DEFAULT '',
                    position TEXT NOT NULL DEFAULT '',
                    opinion_confidence REAL NOT NULL DEFAULT 0.5,
                    confidence REAL NOT NULL,
                    relevance REAL NOT NULL,
                    novelty REAL NOT NULL,
                    interest_score REAL NOT NULL,
                    source_urls_json TEXT NOT NULL DEFAULT '[]',
                    evidence_json TEXT NOT NULL DEFAULT '[]',
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    dedup_key TEXT NOT NULL,
                    notified_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE UNIQUE INDEX IF NOT EXISTS research_findings_dedup
                ON research_findings(dedup_key);

                CREATE INDEX IF NOT EXISTS research_findings_recent
                ON research_findings(created_at DESC);

                CREATE INDEX IF NOT EXISTS research_findings_topic_recent
                ON research_findings(topic_id, created_at DESC);

                CREATE TABLE IF NOT EXISTS mood_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    valence REAL NOT NULL,
                    energy REAL NOT NULL,
                    label TEXT NOT NULL,
                    source TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS company_projects (
                    id TEXT PRIMARY KEY,
                    root TEXT NOT NULL UNIQUE,
                    name TEXT NOT NULL,
                    verify_command TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    state TEXT NOT NULL DEFAULT 'active',
                    consecutive_errors INTEGER NOT NULL DEFAULT 0,
                    last_cycle_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS company_projects_enabled
                ON company_projects(enabled, created_at ASC);

                CREATE TABLE IF NOT EXISTS company_cycles (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    project_id TEXT,
                    state TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    error TEXT NOT NULL DEFAULT '',
                    branch TEXT NOT NULL DEFAULT '',
                    diff_json TEXT NOT NULL DEFAULT '{}',
                    usage_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS company_cycles_recent
                ON company_cycles(created_at DESC);
                """
            )
            added_tier = self._ensure_column(
                db, "memories", "tier", "TEXT NOT NULL DEFAULT 'long'"
            )
            self._ensure_column(db, "memories", "session_id", "TEXT")
            self._ensure_column(
                db, "memories", "importance", "REAL NOT NULL DEFAULT 0.5"
            )
            self._ensure_column(
                db, "memories", "access_count", "INTEGER NOT NULL DEFAULT 0"
            )
            self._ensure_column(db, "memories", "last_accessed_at", "TEXT")
            self._ensure_column(db, "memories", "last_confirmed_at", "TEXT")
            self._ensure_column(
                db, "memories", "protected", "INTEGER NOT NULL DEFAULT 0"
            )
            self._ensure_column(db, "memories", "supersedes_id", "TEXT")
            self._ensure_column(
                db, "memories", "metadata_json", "TEXT NOT NULL DEFAULT '{}'"
            )
            self._ensure_column(
                db, "research_findings", "position", "TEXT NOT NULL DEFAULT ''"
            )
            self._ensure_column(
                db,
                "research_findings",
                "opinion_confidence",
                "REAL NOT NULL DEFAULT 0.5",
            )
            if added_tier:
                # Existing data was Ren's durable store. Preserve that intent while
                # classifying event-like records as medium-horizon episodes.
                db.execute(
                    """
                    UPDATE memories
                    SET tier = CASE
                        WHEN kind IN ('episodic', 'operational') THEN 'medium'
                        ELSE 'long'
                    END
                    """
                )
            db.executescript(
                """
                CREATE INDEX IF NOT EXISTS memories_active_tier_updated
                ON memories(status, tier, updated_at DESC);

                CREATE INDEX IF NOT EXISTS memories_session_updated
                ON memories(session_id, status, updated_at DESC);

                CREATE INDEX IF NOT EXISTS memories_expiry
                ON memories(status, expires_at);

                CREATE INDEX IF NOT EXISTS memory_sessions_updated
                ON memory_sessions(updated_at DESC);

                CREATE INDEX IF NOT EXISTS memory_revisions_memory
                ON memory_revisions(memory_id, id DESC);

                CREATE INDEX IF NOT EXISTS memory_links_from
                ON memory_links(from_memory_id, id DESC);

                CREATE INDEX IF NOT EXISTS memory_links_to
                ON memory_links(to_memory_id, id DESC);

                CREATE INDEX IF NOT EXISTS memory_feedback_memory
                ON memory_feedback(memory_id, id DESC);

                CREATE INDEX IF NOT EXISTS memory_inbox_state_created
                ON memory_inbox(state, created_at);

                CREATE TABLE IF NOT EXISTS graph_nodes (
                    id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    node_type TEXT NOT NULL,
                    properties_json TEXT NOT NULL DEFAULT '{}',
                    source_role TEXT NOT NULL DEFAULT 'system',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS graph_nodes_type
                ON graph_nodes(node_type);

                CREATE VIRTUAL TABLE IF NOT EXISTS graph_nodes_fts USING fts5(
                    node_id UNINDEXED,
                    label,
                    node_type,
                    properties,
                    tokenize='unicode61'
                );

                CREATE TABLE IF NOT EXISTS graph_edges (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
                    target_id TEXT NOT NULL REFERENCES graph_nodes(id) ON DELETE CASCADE,
                    relation TEXT NOT NULL,
                    weight REAL NOT NULL DEFAULT 1.0,
                    properties_json TEXT NOT NULL DEFAULT '{}',
                    source_role TEXT NOT NULL DEFAULT 'system',
                    created_at TEXT NOT NULL,
                    UNIQUE(source_id, target_id, relation)
                );

                CREATE INDEX IF NOT EXISTS graph_edges_source
                ON graph_edges(source_id);

                CREATE INDEX IF NOT EXISTS graph_edges_target
                ON graph_edges(target_id);

                CREATE TABLE IF NOT EXISTS graph_lessons (
                    id TEXT PRIMARY KEY,
                    topic TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    note TEXT NOT NULL,
                    context_json TEXT NOT NULL DEFAULT '{}',
                    source_role TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS graph_lessons_topic
                ON graph_lessons(topic);

                CREATE TABLE IF NOT EXISTS custom_skills (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    description TEXT NOT NULL,
                    runtime TEXT NOT NULL DEFAULT 'python',
                    code TEXT NOT NULL,
                    parameters_schema_json TEXT NOT NULL DEFAULT '{}',
                    dependencies_json TEXT NOT NULL DEFAULT '[]',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    source_role TEXT NOT NULL DEFAULT 'operator',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE INDEX IF NOT EXISTS custom_skills_enabled
                ON custom_skills(enabled);
                """
            )

            # A Core restart or Memory-agent disconnect must never strand work.
            # All startup repairs below run in one explicit transaction so a
            # crash mid-startup can never leave a half-applied migration.
            db.execute("BEGIN IMMEDIATE")
            try:
                db.execute(
                    """
                    UPDATE memory_inbox
                    SET state = 'pending', notified_at = NULL, claimed_at = NULL,
                        updated_at = datetime('now')
                    WHERE state IN ('notified', 'claimed')
                    """
                )
                db.execute(
                    """
                    UPDATE research_missions
                    SET state = CASE WHEN attempts >= 3 THEN 'failed' ELSE 'pending' END,
                        notified_at = NULL, claimed_at = NULL,
                        updated_at = datetime('now')
                    WHERE state IN ('notified', 'claimed')
                    """
                )
                # Confirmed long-term memories are protected from autonomous expiry or
                # consolidation. They remain explicitly editable/forgettable by users.
                db.execute(
                    """
                    UPDATE memories
                    SET protected = 1, expires_at = NULL
                    WHERE tier = 'long' AND confirmed = 1
                    """
                )
                db.execute(
                    """
                    UPDATE memories
                    SET last_confirmed_at = updated_at
                    WHERE confirmed = 1 AND last_confirmed_at IS NULL
                    """
                )
                # Seed one immutable baseline for pre-v2 rows. Re-running startup is
                # idempotent, and subsequent changes append their own snapshots.
                legacy_rows = db.execute(
                    """
                    SELECT m.* FROM memories m
                    WHERE NOT EXISTS (
                        SELECT 1 FROM memory_revisions r WHERE r.memory_id = m.id
                    )
                    """
                ).fetchall()
                for row in legacy_rows:
                    raw = dict(row)
                    try:
                        tags = json.loads(raw.get("tags_json") or "[]")
                    except (TypeError, ValueError):
                        tags = []
                    try:
                        metadata = json.loads(raw.get("metadata_json") or "{}")
                    except (TypeError, ValueError):
                        metadata = {}
                    snapshot = {
                        "id": raw["id"],
                        "kind": raw["kind"],
                        "title": raw["title"],
                        "content": raw["content"],
                        "source": raw["source"],
                        "confidence": raw["confidence"],
                        "sensitivity": raw["sensitivity"],
                        "tags": tags,
                        "status": raw["status"],
                        "confirmed": bool(raw["confirmed"]),
                        "expires_at": raw.get("expires_at"),
                        "tier": raw.get("tier") or "long",
                        "session_id": raw.get("session_id"),
                        "importance": raw.get("importance", 0.5),
                        "metadata": metadata,
                        "access_count": raw.get("access_count", 0),
                        "last_accessed_at": raw.get("last_accessed_at"),
                        "last_confirmed_at": raw.get("last_confirmed_at"),
                        "protected": bool(raw.get("protected", 0)),
                        "supersedes_id": raw.get("supersedes_id"),
                        "created_at": raw["created_at"],
                        "updated_at": raw["updated_at"],
                    }
                    db.execute(
                        """
                        INSERT INTO memory_revisions(
                            memory_id, action, snapshot_json, actor, created_at
                        ) VALUES (?, 'migration-baseline', ?, 'schema-migration', ?)
                        """,
                        (
                            raw["id"],
                            json.dumps(snapshot, ensure_ascii=False, default=str),
                            raw["updated_at"],
                        ),
                    )
                # Repair the derived search index on every startup. The authoritative
                # rows remain in `memories`, so an interrupted write cannot cause recall
                # to silently lose otherwise valid records.
                db.execute("DELETE FROM memories_fts")
                db.execute(
                    """
                    INSERT INTO memories_fts(memory_id, title, content, tags)
                    SELECT id, title, content,
                           replace(replace(tags_json, '[', ''), ']', '')
                    FROM memories
                    WHERE status = 'active'
                    """
                )
                db.execute("DELETE FROM graph_nodes_fts")
                db.execute(
                    """
                    INSERT INTO graph_nodes_fts(node_id, label, node_type, properties)
                    SELECT id, label, node_type, properties_json
                    FROM graph_nodes
                    """
                )
                db.execute(
                    "UPDATE jobs SET state = 'queued', progress = 'Recovered after restart' "
                    "WHERE state IN ('running', 'verifying')"
                )
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    @staticmethod
    def _ensure_column(
        db: sqlite3.Connection, table: str, column: str, declaration: str
    ) -> bool:
        columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
        if column in columns:
            return False
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
        return True

    async def execute(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> int:
        async with self._write_lock:
            return await asyncio.to_thread(self._execute_sync, sql, parameters)

    async def transaction(
        self, statements: Sequence[tuple[str, Sequence[Any]]]
    ) -> list[int]:
        """Execute a parameterized write batch atomically under the write lock."""

        async with self._write_lock:
            return await asyncio.to_thread(self._transaction_sync, statements)

    def _transaction_sync(
        self, statements: Sequence[tuple[str, Sequence[Any]]]
    ) -> list[int]:
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                counts = [
                    db.execute(sql, parameters).rowcount
                    for sql, parameters in statements
                ]
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
            return counts

    def _execute_sync(self, sql: str, parameters: Sequence[Any]) -> int:
        with self.connect() as db:
            cursor = db.execute(sql, parameters)
            return cursor.rowcount

    async def executescript(self, sql: str) -> None:
        async with self._write_lock:
            await asyncio.to_thread(self._executescript_sync, sql)

    def _executescript_sync(self, sql: str) -> None:
        with self.connect() as db:
            db.executescript(sql)

    async def fetch_one(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> dict[str, Any] | None:
        return await asyncio.to_thread(self._fetch_one_sync, sql, parameters)

    def _fetch_one_sync(
        self, sql: str, parameters: Sequence[Any]
    ) -> dict[str, Any] | None:
        with self.connect() as db:
            row = db.execute(sql, parameters).fetchone()
            return dict(row) if row else None

    async def fetch_all(
        self, sql: str, parameters: Sequence[Any] = ()
    ) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._fetch_all_sync, sql, parameters)

    def _fetch_all_sync(
        self, sql: str, parameters: Sequence[Any]
    ) -> list[dict[str, Any]]:
        with self.connect() as db:
            return [dict(row) for row in db.execute(sql, parameters).fetchall()]

    async def audit(
        self, actor: str, action: str, subject: str | None, detail: dict[str, Any]
    ) -> None:
        from datetime import UTC, datetime

        await self.execute(
            "INSERT INTO audit_log(actor, action, subject, detail_json, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                actor,
                action,
                subject,
                json.dumps(detail, ensure_ascii=False, default=str),
                datetime.now(UTC).isoformat(),
            ),
        )
