from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from .database import Database
from .events import EventHub
from .memory import MemoryStore
from .models import MemoryKind, MemoryRecord, MemoryTier


MemoryDispatch = Callable[[], Awaitable[bool]]


class MemoryCurator:
    """Durable blackboard and dispatcher for Ren's silent Memory agent.

    Source payloads are referenced by memory id rather than copied into a second
    store. This preserves the privacy filtering and revision history enforced by
    MemoryStore while giving the cloud curator an at-least-once work contract.
    """

    MAX_ATTEMPTS = 3

    def __init__(
        self,
        database: Database,
        memory: MemoryStore,
        events: EventHub,
        briefing_path: Path,
        graph: Any | None = None,
    ) -> None:
        self.db = database
        self.memory = memory
        self.events = events
        self.briefing_path = briefing_path
        self.graph = graph
        self._dispatch: MemoryDispatch | None = None
        self._wake = asyncio.Event()
        self._lock = asyncio.Lock()
        self._worker: asyncio.Task[None] | None = None

    def set_dispatch(self, callback: MemoryDispatch) -> None:
        self._dispatch = callback

    def set_graph(self, graph: Any) -> None:
        self.graph = graph

    def wake(self) -> None:
        self._wake.set()

    async def start(self) -> None:
        await self.recover_claims()
        await self.refresh_briefing()
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(
                self._run(), name="ren-memory-curator"
            )

    async def stop(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None
        await self.refresh_briefing()

    async def enqueue(
        self,
        source: MemoryRecord | None,
        *,
        event_type: str,
        source_role: str,
    ) -> str | None:
        if source is None:
            return None
        identifier = str(uuid4())
        now = datetime.now(UTC).isoformat()
        inserted = await self.db.execute(
            """
            INSERT OR IGNORE INTO memory_inbox(
                id, source_memory_id, source_role, event_type, state,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'pending', ?, ?)
            """,
            (identifier, source.id, source_role, event_type, now, now),
        )
        if inserted:
            await self.db.audit(
                source_role,
                "memory.inbox_enqueued",
                identifier,
                {"source_memory_id": source.id, "event_type": event_type},
            )
            self._wake.set()
            return identifier
        return None

    async def claim(self, *, limit: int = 8) -> dict[str, Any]:
        limit = max(1, min(int(limit), 8))
        async with self._lock:
            existing = await self.db.fetch_all(
                """
                SELECT * FROM memory_inbox
                WHERE state = 'claimed'
                ORDER BY created_at ASC LIMIT ?
                """,
                (limit,),
            )
            if existing:
                rows = existing
            else:
                rows = await self.db.fetch_all(
                    """
                    SELECT * FROM memory_inbox
                    WHERE (state = 'notified' AND attempts <= ?)
                       OR (state = 'pending' AND attempts < ?)
                    ORDER BY CASE state WHEN 'notified' THEN 0 ELSE 1 END,
                             created_at ASC
                    LIMIT ?
                    """,
                    (self.MAX_ATTEMPTS, self.MAX_ATTEMPTS, limit),
                )
                if rows:
                    now = datetime.now(UTC).isoformat()
                    await self.db.transaction(
                        [
                            (
                                """
                                UPDATE memory_inbox
                                SET state = 'claimed',
                                    attempts = CASE WHEN state = 'pending' THEN attempts + 1 ELSE attempts END,
                                    claimed_at = ?, updated_at = ?
                                WHERE id = ? AND state IN ('notified', 'pending')
                                """,
                                (now, now, row["id"]),
                            )
                            for row in rows
                        ]
                    )
                    rows = await self.db.fetch_all(
                        f"SELECT * FROM memory_inbox WHERE id IN ({','.join('?' for _ in rows)}) ORDER BY created_at ASC",
                        tuple(row["id"] for row in rows),
                    )
        items: list[dict[str, Any]] = []
        unavailable_ids: list[str] = []
        for row in rows:
            item = await self._hydrate(row)
            if item is None:
                unavailable_ids.append(str(row["id"]))
            else:
                items.append(item)
        if unavailable_ids:
            await self._complete_unavailable(unavailable_ids)
        return {
            "state": "claimed" if items else "idle",
            "items": items,
            "skipped_ids": unavailable_ids,
            "instructions": (
                "Extract only durable, source-grounded facts. Use ren.memory.propose "
                "with stable subject/memory_key slots, then complete every inbox id. "
                "Do not infer secrets, intent, emotion, or facts absent from evidence."
            ),
        }

    async def complete(self, ids: list[str], note: str = "") -> dict[str, Any]:
        clean_ids = self._clean_ids(ids)
        if not clean_ids:
            raise ValueError("at least one inbox id is required")
        now = datetime.now(UTC).isoformat()
        placeholders = ",".join("?" for _ in clean_ids)
        changed = await self.db.execute(
            f"""
            UPDATE memory_inbox
            SET state = 'completed', completed_at = ?, curator_note = ?,
                error = '', updated_at = ?
            WHERE id IN ({placeholders}) AND state = 'claimed'
            """,
            (now, note[:2000], now, *clean_ids),
        )
        if getattr(self, "graph", None) is not None:
            try:
                for inbox_id in clean_ids:
                    row = await self.db.fetch_one(
                        "SELECT m.* FROM memories m JOIN memory_inbox i ON m.id = i.source_memory_id WHERE i.id = ?",
                        (inbox_id,),
                    )
                    if row:
                        title = row.get("title", "")
                        kind = row.get("kind", "memory")
                        m_id = row.get("id", "")
                        node_id = f"mem:{m_id[:8]}"
                        await self.graph.plant_node(
                            node_id=node_id,
                            label=title or f"Memory {m_id[:8]}",
                            node_type=kind,
                            properties={"content": str(row.get("content", ""))[:500]},
                            source_role="memory",
                        )
            except Exception:
                pass

        await self.refresh_briefing()
        await self.events.broadcast(
            {
                "type": "memory.curated",
                "payload": {"ids": clean_ids, "completed": changed},
            }
        )
        self._wake.set()
        return {"completed": changed, "ids": clean_ids}

    async def fail(self, ids: list[str], error: str) -> dict[str, Any]:
        clean_ids = self._clean_ids(ids)
        if not clean_ids:
            raise ValueError("at least one inbox id is required")
        now = datetime.now(UTC).isoformat()
        placeholders = ",".join("?" for _ in clean_ids)
        changed = await self.db.execute(
            f"""
            UPDATE memory_inbox
            SET state = CASE WHEN attempts >= ? THEN 'failed' ELSE 'pending' END,
                notified_at = NULL, claimed_at = NULL, error = ?, updated_at = ?
            WHERE id IN ({placeholders}) AND state = 'claimed'
            """,
            (self.MAX_ATTEMPTS, error[:2000], now, *clean_ids),
        )
        self._wake.set()
        return {"updated": changed, "ids": clean_ids}

    async def recover_claims(self) -> int:
        now = datetime.now(UTC).isoformat()
        changed = await self.db.execute(
            """
            UPDATE memory_inbox
            SET state = CASE WHEN attempts >= ? THEN 'failed' ELSE 'pending' END,
                notified_at = NULL, claimed_at = NULL, updated_at = ?
            WHERE state IN ('notified', 'claimed')
            """,
            (self.MAX_ATTEMPTS, now),
        )
        if changed:
            self._wake.set()
        return changed

    async def status(self) -> dict[str, Any]:
        rows = await self.db.fetch_all(
            "SELECT state, COUNT(*) AS count FROM memory_inbox GROUP BY state"
        )
        counts = {str(row["state"]): int(row["count"]) for row in rows}
        oldest = await self.db.fetch_one(
            """
            SELECT created_at FROM memory_inbox
            WHERE state IN ('pending', 'notified', 'claimed')
            ORDER BY created_at ASC LIMIT 1
            """
        )
        oldest_at = str(oldest["created_at"]) if oldest is not None else None
        parsed_oldest = self._parse_time(oldest_at)
        oldest_age_seconds = (
            max(0.0, (datetime.now(UTC) - parsed_oldest).total_seconds())
            if parsed_oldest is not None
            else None
        )
        backlog = sum(counts.get(state, 0) for state in ("pending", "notified", "claimed"))
        return {
            "counts": counts,
            "backlog": backlog,
            "batch_size": 8,
            "oldest_unresolved_at": oldest_at,
            "oldest_unresolved_age_seconds": oldest_age_seconds,
            "needs_attention": counts.get("failed", 0) > 0,
            "briefing_path": str(self.briefing_path),
        }

    async def briefing(self) -> dict[str, Any]:
        if not self.briefing_path.exists():
            await self.refresh_briefing()
        return {
            "path": str(self.briefing_path),
            "content": self.briefing_path.read_text(encoding="utf-8"),
            "source_of_truth": "ren.db",
        }

    async def refresh_briefing(self) -> Path:
        records = await self.memory.search("", limit=100)
        durable = [
            record
            for record in records
            if record.tier is not MemoryTier.SHORT or record.importance >= 0.7
        ]
        sections: dict[str, list[MemoryRecord]] = {
            "Profile and relationships": [],
            "Knowledge and decisions": [],
            "Procedures and task lessons": [],
            "Commitments": [],
            "Recent high-signal episodes": [],
        }
        for record in durable:
            if record.kind in {MemoryKind.CORE, MemoryKind.RELATIONSHIP, MemoryKind.BOUNDARY}:
                sections["Profile and relationships"].append(record)
            elif record.kind is MemoryKind.OPERATIONAL:
                sections["Procedures and task lessons"].append(record)
            elif record.kind is MemoryKind.COMMITMENT:
                sections["Commitments"].append(record)
            elif record.kind is MemoryKind.EPISODIC:
                sections["Recent high-signal episodes"].append(record)
            else:
                sections["Knowledge and decisions"].append(record)

        lines = [
            "# Ren shared memory briefing",
            "",
            "Generated from Ren's local versioned SQLite memory. This file is a read-only view; ren.db is authoritative.",
            f"Updated: {datetime.now(UTC).isoformat()}",
        ]
        for heading, values in sections.items():
            lines.extend(["", f"## {heading}", ""])
            if not values:
                lines.append("- No active records.")
                continue
            for record in values[:30]:
                evidence = record.metadata.get("evidence") or []
                evidence_text = f" Evidence: {'; '.join(str(v) for v in evidence[:2])}" if evidence else ""
                content = " ".join(record.content.split())[:1000]
                lines.append(
                    f"- **{record.title}** — {content} "
                    f"[id={record.id}; tier={record.tier.value}; source={record.source}]"
                    f"{evidence_text}"
                )
        self.briefing_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.briefing_path.with_suffix(".tmp")
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        temporary.replace(self.briefing_path)
        return self.briefing_path

    async def _run(self) -> None:
        while True:
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=30)
            except TimeoutError:
                pass
            self._wake.clear()
            if self._dispatch is None:
                continue
            await self._recover_stale()
            unresolved = await self.db.fetch_one(
                "SELECT id FROM memory_inbox WHERE state IN ('notified', 'claimed') LIMIT 1"
            )
            if unresolved is not None:
                continue
            pending = await self.db.fetch_one(
                "SELECT id FROM memory_inbox WHERE state = 'pending' AND attempts < ? ORDER BY created_at ASC LIMIT 1",
                (self.MAX_ATTEMPTS,),
            )
            if pending is None:
                continue
            now = datetime.now(UTC).isoformat()
            await self.db.execute(
                "UPDATE memory_inbox SET state = 'notified', attempts = attempts + 1, notified_at = ?, updated_at = ? WHERE id = ? AND state = 'pending'",
                (now, now, pending["id"]),
            )
            try:
                dispatched = await self._dispatch()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                dispatched = False
                await self.db.audit(
                    "memory-curator", "memory.dispatch_failed", pending["id"], {"error": str(exc)}
                )
            if not dispatched:
                await self.db.execute(
                    "UPDATE memory_inbox SET state = 'pending', attempts = MAX(attempts - 1, 0), notified_at = NULL, updated_at = ? WHERE id = ? AND state = 'notified'",
                    (datetime.now(UTC).isoformat(), pending["id"]),
                )

    async def _recover_stale(self) -> int:
        """Retry abandoned prompts/claims without allowing an infinite loop."""

        now = datetime.now(UTC)
        changed = await self.db.execute(
            """
            UPDATE memory_inbox
            SET state = CASE WHEN attempts >= ? THEN 'failed' ELSE 'pending' END,
                notified_at = NULL, claimed_at = NULL,
                error = 'Memory agent did not finish the durable claim in time',
                updated_at = ?
            WHERE (state = 'notified' AND notified_at < ?)
               OR (state = 'claimed' AND claimed_at < ?)
            """,
            (
                self.MAX_ATTEMPTS,
                now.isoformat(),
                (now - timedelta(seconds=90)).isoformat(),
                (now - timedelta(minutes=10)).isoformat(),
            ),
        )
        if changed:
            await self.db.audit(
                "memory-curator",
                "memory.stale_claim_recovered",
                None,
                {"count": changed},
            )
            self._wake.set()
        return changed

    async def _hydrate(self, row: dict[str, Any]) -> dict[str, Any] | None:
        source = await self.memory.get(str(row["source_memory_id"]))
        if source is None or source.status != "active":
            return None
        return {
            "inbox_id": row["id"],
            "event_type": row["event_type"],
            "source_role": row["source_role"],
            "attempt": row["attempts"],
            "memory": {
                "id": source.id,
                "kind": source.kind.value,
                "tier": source.tier.value,
                "title": source.title,
                "content": source.content,
                "source": source.source,
                "created_at": source.created_at.isoformat(),
                "metadata": source.metadata,
            },
        }

    async def _complete_unavailable(self, ids: list[str]) -> int:
        """Resolve claims whose privacy-filtered source no longer exists.

        A forgotten or expired source must not strand the single-flight curator
        queue. The inbox reference is retained as an audit trail, but no source
        content is recovered or copied.
        """

        clean_ids = self._clean_ids(ids)
        if not clean_ids:
            return 0
        now = datetime.now(UTC).isoformat()
        placeholders = ",".join("?" for _ in clean_ids)
        changed = await self.db.execute(
            f"""
            UPDATE memory_inbox
            SET state = 'completed', completed_at = ?,
                curator_note = 'Source memory is unavailable; safely skipped',
                error = '', updated_at = ?
            WHERE id IN ({placeholders}) AND state = 'claimed'
            """,
            (now, now, *clean_ids),
        )
        if changed:
            await self.db.audit(
                "memory-curator",
                "memory.unavailable_sources_skipped",
                None,
                {"ids": clean_ids, "count": changed},
            )
            self._wake.set()
        return changed

    @staticmethod
    def _parse_time(value: Any) -> datetime | None:
        if value is None:
            return None
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC)

    @staticmethod
    def _clean_ids(ids: list[str]) -> list[str]:
        return list(dict.fromkeys(value.strip() for value in ids if value.strip()))[:8]
