from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from .database import Database
from .models import MemoryCreate, MemoryKind, MemoryRecord, MemoryTier


class MemoryStore:
    """Persistent three-tier memory with lexical recall and safe consolidation.

    Short-term memories retain the current conversation/session, medium-term
    memories retain episodes, and long-term memories form Ren's durable profile.
    No maintenance operation physically deletes a memory. Confirmed long-term
    records are protected from autonomous expiry, consolidation, or forgetting.
    """

    SHORT_RETENTION = timedelta(days=7)
    _TIER_ORDER = {
        MemoryTier.SHORT: 0,
        MemoryTier.MEDIUM: 1,
        MemoryTier.LONG: 2,
    }
    _SECRET_PATTERNS = (
        re.compile(
            r"\b(?:password|passcode|pin|otp|one[- ]time(?: password| code)?|"
            r"api[_ -]?key|access[_ -]?token|refresh[_ -]?token|secret)\b\s*[:=]\s*\S+",
            re.IGNORECASE,
        ),
        re.compile(r"\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{12,}\b", re.IGNORECASE),
        re.compile(r"\b(?:\d[ -]*?){13,19}\b"),
    )

    def __init__(self, database: Database) -> None:
        self.db = database
        self._session_id: str | None = None

    @property
    def current_session_id(self) -> str | None:
        return self._session_id

    async def start_session(
        self,
        *,
        session_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> str:
        """Start (or resume) the in-process session used by short-term recall."""

        identifier = (session_id or str(uuid4())).strip()
        if not identifier or len(identifier) > 100:
            raise ValueError("session_id must contain 1 to 100 characters")
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            """
            INSERT INTO memory_sessions(
                id, started_at, updated_at, metadata_json
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                updated_at = excluded.updated_at,
                closed_at = NULL,
                metadata_json = excluded.metadata_json
            """,
            (
                identifier,
                now,
                now,
                json.dumps(metadata or {}, ensure_ascii=False),
            ),
        )
        self._session_id = identifier
        return identifier

    async def end_session(
        self,
        *,
        summary: str | None = None,
        actor: str = "memory-session",
        sensitivity: int = 0,
    ) -> dict[str, Any]:
        """Close the current session and optionally retain a medium-term summary."""

        session_id = self._session_id
        if session_id is None:
            return {"closed": False, "session_id": None, "summary_memory_id": None}

        summary_memory: MemoryRecord | None = None
        summary_mode = "none"
        clean_summary = (summary or "").strip()
        if clean_summary and sensitivity < 2 and not self._contains_secret(clean_summary):
            summary_memory = await self.add(
                MemoryCreate(
                    kind=MemoryKind.EPISODIC,
                    tier=MemoryTier.MEDIUM,
                    session_id=session_id,
                    title="Session summary",
                    content=clean_summary[:12000],
                    source="session-summary",
                    confidence=0.8,
                    sensitivity=sensitivity,
                    importance=0.65,
                    tags=["session", "summary"],
                    confirmed=True,
                    metadata={
                        "archive_type": "provided-session-summary",
                        "session_id": session_id,
                    },
                ),
                actor=actor,
            )
            summary_mode = "provided"
        elif not clean_summary:
            transcript = await self._build_session_transcript(session_id)
            if transcript is not None:
                summary_memory = await self.add(
                    MemoryCreate(
                        kind=MemoryKind.EPISODIC,
                        tier=MemoryTier.MEDIUM,
                        session_id=session_id,
                        title="Session transcript archive",
                        content=transcript["content"],
                        source="session-transcript",
                        confidence=1.0,
                        sensitivity=transcript["sensitivity"],
                        importance=0.6,
                        tags=["session", "transcript", "archive"],
                        confirmed=True,
                        metadata={
                            "archive_type": "deterministic-session-transcript",
                            "session_id": session_id,
                            "source_memory_ids": transcript["source_memory_ids"],
                            "source_count": transcript["source_count"],
                            "truncated": transcript["truncated"],
                        },
                    ),
                    actor=actor,
                )
                summary_mode = "transcript"

        now = datetime.now(UTC).isoformat()
        stored_summary = clean_summary or (
            summary_memory.content if summary_mode == "transcript" and summary_memory else None
        )
        await self.db.execute(
            """
            UPDATE memory_sessions
            SET updated_at = ?, closed_at = ?, summary = ?
            WHERE id = ?
            """,
            (
                now,
                now,
                stored_summary[:12000] if stored_summary else None,
                session_id,
            ),
        )
        self._session_id = None
        await self.db.audit(
            actor,
            "memory.session_closed",
            session_id,
            {
                "summary_memory_id": summary_memory.id if summary_memory else None,
                "summary_mode": summary_mode,
            },
        )
        return {
            "closed": True,
            "session_id": session_id,
            "summary_memory_id": summary_memory.id if summary_memory else None,
            "summary_mode": summary_mode,
        }

    async def record_exchange(
        self,
        user_text: str,
        assistant_text: str = "",
        *,
        source: str = "conversation",
        importance: float = 0.35,
        sensitivity: int = 0,
    ) -> MemoryRecord | None:
        """Persist a privacy-filtered conversation exchange as short-term memory.

        Callers should invoke this after a completed turn. Likely credentials,
        financial account numbers, and highly sensitive exchanges are rejected
        rather than persisted.
        """

        user_text = user_text.strip()
        assistant_text = assistant_text.strip()
        if not user_text and not assistant_text:
            return None
        combined = "\n".join(part for part in (user_text, assistant_text) if part)
        if sensitivity >= 2 or self._contains_secret(combined):
            await self.db.audit(
                "memory-privacy",
                "memory.exchange_skipped",
                None,
                {"reason": "sensitive_content", "source": source},
            )
            return None

        session_id = await self._ensure_session()
        content_parts: list[str] = []
        if user_text:
            content_parts.append(f"User: {user_text[:5500]}")
        if assistant_text:
            content_parts.append(f"Ren: {assistant_text[:5500]}")
        title_seed = user_text or assistant_text or "Conversation"
        title = "Conversation: " + " ".join(title_seed.split())[:120]
        return await self.add(
            MemoryCreate(
                kind=MemoryKind.EPISODIC,
                tier=MemoryTier.SHORT,
                session_id=session_id,
                title=title,
                content="\n".join(content_parts)[:12000],
                source=source,
                confidence=1.0,
                sensitivity=sensitivity,
                importance=importance,
                tags=["conversation", "session"],
                confirmed=True,
            ),
            actor="memory-session",
        )

    async def add(self, create: MemoryCreate, actor: str) -> MemoryRecord:
        now = datetime.now(UTC)
        tier = create.tier or self._default_tier(create.kind)
        session_id = create.session_id
        if tier == MemoryTier.SHORT and not session_id:
            session_id = await self._ensure_session()
        expires_at = create.expires_at
        if tier == MemoryTier.SHORT and expires_at is None:
            expires_at = now + self.SHORT_RETENTION
        if tier == MemoryTier.LONG and create.confirmed:
            expires_at = None
        importance = (
            create.importance
            if create.importance is not None
            else self._default_importance(create.kind)
        )
        payload = create.model_dump()
        payload.update(
            {
                "tier": tier,
                "session_id": session_id,
                "expires_at": expires_at,
                "importance": importance,
                "protected": bool(tier == MemoryTier.LONG and create.confirmed),
                "last_confirmed_at": now if create.confirmed else None,
                "created_at": now,
                "updated_at": now,
            }
        )
        record = MemoryRecord(**payload)
        await self.db.transaction(
            (
                (
                    """
                    INSERT INTO memories(
                        id, kind, title, content, source, confidence, sensitivity,
                        tags_json, status, confirmed, expires_at, created_at, updated_at,
                        tier, session_id, importance, access_count, last_accessed_at,
                        last_confirmed_at, protected, supersedes_id, metadata_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.id,
                        record.kind.value,
                        record.title,
                        record.content,
                        record.source,
                        record.confidence,
                        record.sensitivity,
                        json.dumps(record.tags, ensure_ascii=False),
                        record.status,
                        1 if record.confirmed else 0,
                        record.expires_at.isoformat() if record.expires_at else None,
                        record.created_at.isoformat(),
                        record.updated_at.isoformat(),
                        record.tier.value,
                        record.session_id,
                        record.importance,
                        record.access_count,
                        None,
                        record.last_confirmed_at.isoformat()
                        if record.last_confirmed_at
                        else None,
                        1 if record.protected else 0,
                        record.supersedes_id,
                        json.dumps(record.metadata, ensure_ascii=False),
                    ),
                ),
                (
                    "INSERT INTO memories_fts(memory_id, title, content, tags) VALUES (?, ?, ?, ?)",
                    (record.id, record.title, record.content, " ".join(record.tags)),
                ),
                (
                    """
                    INSERT INTO memory_revisions(
                        memory_id, action, snapshot_json, actor, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        record.id,
                        "created",
                        json.dumps(record.model_dump(mode="json"), ensure_ascii=False),
                        actor,
                        now.isoformat(),
                    ),
                ),
            )
        )
        await self.db.audit(
            actor,
            "memory.created",
            record.id,
            {
                "kind": record.kind.value,
                "tier": record.tier.value,
                "sensitivity": record.sensitivity,
                "session_id": record.session_id,
            },
        )
        return record

    async def get(self, memory_id: str) -> MemoryRecord | None:
        row = await self.db.fetch_one(
            "SELECT * FROM memories WHERE id = ?", (memory_id,)
        )
        return self._from_row(row) if row else None

    async def search(
        self,
        query: str,
        *,
        kinds: list[MemoryKind] | None = None,
        tiers: list[MemoryTier] | None = None,
        session_id: str | None = None,
        limit: int = 8,
        include_unconfirmed: bool = False,
    ) -> list[MemoryRecord]:
        limit = max(1, min(int(limit), 100))
        now = datetime.now(UTC).isoformat()
        clauses = [
            "m.status = 'active'",
            "(m.expires_at IS NULL OR m.expires_at > ?)",
        ]
        parameters: list[Any] = [now]
        if not include_unconfirmed:
            clauses.append("m.confirmed = 1")
        if kinds:
            placeholders = ",".join("?" for _ in kinds)
            clauses.append(f"m.kind IN ({placeholders})")
            parameters.extend(kind.value for kind in kinds)
        if tiers:
            placeholders = ",".join("?" for _ in tiers)
            clauses.append(f"m.tier IN ({placeholders})")
            parameters.extend(tier.value for tier in tiers)
        if session_id is not None:
            clauses.append("m.session_id = ?")
            parameters.append(session_id)

        if query.strip():
            safe_query = self._fts_query(query)
            if not safe_query:
                return []
            sql = f"""
                SELECT m.*
                FROM memories_fts f
                JOIN memories m ON m.id = f.memory_id
                WHERE memories_fts MATCH ? AND {' AND '.join(clauses)}
                ORDER BY bm25(memories_fts), m.importance DESC,
                         m.confidence DESC, m.updated_at DESC
                LIMIT ?
            """
            parameters = [safe_query, *parameters, limit]
        else:
            sql = f"""
                SELECT m.* FROM memories m
                WHERE {' AND '.join(clauses)}
                ORDER BY m.importance DESC, m.updated_at DESC LIMIT ?
            """
            parameters.append(limit)

        rows = await self.db.fetch_all(sql, parameters)
        return [self._from_row(row) for row in rows]

    async def context(
        self, query: str, limit: int = 6, session_id: str | None = None
    ) -> dict[str, Any]:
        """Return balanced recall from the active session, episodes, and profile."""

        limit = max(1, min(int(limit), 24))
        await self.expire_due(actor="memory-maintenance")
        active_session = session_id or self._session_id

        relevant = await self.search(query, limit=max(limit * 3, 8)) if query.strip() else []
        short = (
            await self.search(
                "",
                tiers=[MemoryTier.SHORT],
                session_id=active_session,
                limit=max(2, limit),
            )
            if active_session
            else []
        )
        anchors = await self.search(
            "",
            kinds=[
                MemoryKind.CORE,
                MemoryKind.BOUNDARY,
                MemoryKind.RELATIONSHIP,
                MemoryKind.COMMITMENT,
                MemoryKind.SEMANTIC,
            ],
            tiers=[MemoryTier.LONG],
            limit=max(2, limit),
        )
        episodes = await self.search(
            "",
            tiers=[MemoryTier.MEDIUM],
            limit=max(2, limit),
        )
        recent = await self.search("", limit=max(limit * 2, 8))

        buckets: list[tuple[str, list[MemoryRecord]]] = []
        if relevant:
            buckets.extend(
                [
                    ("query_match", relevant),
                    ("current_session", short),
                    ("query_match", relevant[1:]),
                    ("profile_anchor", anchors),
                    ("recent_episode", episodes),
                ]
            )
        else:
            buckets.extend(
                [
                    ("current_session", short),
                    ("profile_anchor", anchors),
                    ("recent_episode", episodes),
                    ("recent", recent),
                ]
            )

        selected: list[tuple[MemoryRecord, str]] = []
        seen: set[str] = set()
        positions = [0 for _ in buckets]
        while len(selected) < limit:
            made_progress = False
            for index, (reason, records) in enumerate(buckets):
                while positions[index] < len(records):
                    candidate = records[positions[index]]
                    positions[index] += 1
                    if candidate.id in seen:
                        continue
                    selected.append((candidate, reason))
                    seen.add(candidate.id)
                    made_progress = True
                    break
                if len(selected) >= limit:
                    break
            if not made_progress:
                break

        if selected:
            now = datetime.now(UTC).isoformat()
            placeholders = ",".join("?" for _ in selected)
            await self.db.execute(
                f"""
                UPDATE memories
                SET access_count = access_count + 1, last_accessed_at = ?
                WHERE id IN ({placeholders})
                """,
                (now, *(memory.id for memory, _ in selected)),
            )

        return {
            "query": query,
            "session_id": active_session,
            "memory_model": "three-tier",
            "memories": [
                {
                    "id": memory.id,
                    "tier": memory.tier.value,
                    "kind": memory.kind.value,
                    "title": memory.title,
                    "content": memory.content,
                    "confidence": memory.confidence,
                    "importance": memory.importance,
                    "reason": reason,
                    "updated_at": memory.updated_at.isoformat(),
                }
                for memory, reason in selected
            ],
        }

    async def update(
        self,
        memory_id: str,
        updates: dict[str, Any],
        actor: str,
        *,
        automatic: bool = False,
    ) -> MemoryRecord | None:
        current = await self.get(memory_id)
        if current is None:
            return None
        allowed = {
            "title",
            "content",
            "confidence",
            "sensitivity",
            "tags",
            "status",
            "confirmed",
            "expires_at",
            "tier",
            "session_id",
            "importance",
            "metadata",
            "protected",
            "supersedes_id",
        }
        accepted = {key: value for key, value in updates.items() if key in allowed}
        if automatic and current.tier == MemoryTier.LONG and current.confirmed:
            if accepted:
                await self.db.audit(
                    actor,
                    "memory.maintenance_skipped",
                    memory_id,
                    {"reason": "confirmed_long_term_is_protected"},
                )
                return current

        payload = current.model_dump()
        payload.update(accepted)
        payload["updated_at"] = datetime.now(UTC)
        if accepted.get("confirmed") is True and not current.confirmed:
            payload["last_confirmed_at"] = payload["updated_at"]
        if payload.get("tier") is None:
            payload["tier"] = current.tier
        tier = MemoryTier(payload["tier"])
        if tier == MemoryTier.LONG and bool(payload.get("confirmed")):
            payload["protected"] = True
            payload["expires_at"] = None
        updated = MemoryRecord(**payload)
        statements: list[tuple[str, tuple[Any, ...]]] = [
            (
                """
                UPDATE memories SET title=?, content=?, confidence=?, sensitivity=?,
                    tags_json=?, status=?, confirmed=?, expires_at=?, updated_at=?,
                    tier=?, session_id=?, importance=?, protected=?, supersedes_id=?,
                    metadata_json=?, last_confirmed_at=?
                WHERE id=?
                """,
                (
                    updated.title,
                    updated.content,
                    updated.confidence,
                    updated.sensitivity,
                    json.dumps(updated.tags, ensure_ascii=False),
                    updated.status,
                    1 if updated.confirmed else 0,
                    updated.expires_at.isoformat() if updated.expires_at else None,
                    updated.updated_at.isoformat(),
                    updated.tier.value,
                    updated.session_id,
                    updated.importance,
                    1 if updated.protected else 0,
                    updated.supersedes_id,
                    json.dumps(updated.metadata, ensure_ascii=False),
                    updated.last_confirmed_at.isoformat()
                    if updated.last_confirmed_at
                    else None,
                    memory_id,
                ),
            ),
            ("DELETE FROM memories_fts WHERE memory_id = ?", (memory_id,)),
        ]
        if updated.status == "active":
            statements.append(
                (
                    "INSERT INTO memories_fts(memory_id, title, content, tags) VALUES (?, ?, ?, ?)",
                    (memory_id, updated.title, updated.content, " ".join(updated.tags)),
                )
            )
        statements.append(
            (
                """
                INSERT INTO memory_revisions(
                    memory_id, action, snapshot_json, actor, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    memory_id,
                    "updated",
                    json.dumps(updated.model_dump(mode="json"), ensure_ascii=False),
                    actor,
                    updated.updated_at.isoformat(),
                ),
            )
        )
        await self.db.transaction(statements)
        await self.db.audit(actor, "memory.updated", memory_id, self._json_safe(accepted))
        return updated

    async def promote(
        self,
        memory_id: str,
        target_tier: MemoryTier,
        *,
        actor: str,
        reason: str = "",
        automatic: bool = False,
    ) -> MemoryRecord:
        current = await self.get(memory_id)
        if current is None:
            raise KeyError(memory_id)
        target_tier = MemoryTier(target_tier)
        if self._TIER_ORDER[target_tier] < self._TIER_ORDER[current.tier]:
            raise ValueError("promotion cannot move a memory to a shorter retention tier")
        if target_tier == MemoryTier.LONG and not current.confirmed:
            raise ValueError("unconfirmed memory cannot be promoted to long-term")
        if automatic and target_tier == MemoryTier.LONG and current.sensitivity > 0:
            raise ValueError("sensitive memory requires explicit review before long-term promotion")
        updated = await self.update(
            memory_id,
            {
                "tier": target_tier,
                "expires_at": None if target_tier != MemoryTier.SHORT else current.expires_at,
                "protected": target_tier == MemoryTier.LONG and current.confirmed,
            },
            actor,
            automatic=automatic,
        )
        if updated is None:
            raise KeyError(memory_id)
        await self.db.audit(
            actor,
            "memory.promoted",
            memory_id,
            {
                "from": current.tier.value,
                "to": target_tier.value,
                "reason": reason,
                "automatic": automatic,
            },
        )
        return updated

    async def expire_due(self, *, actor: str = "memory-maintenance") -> list[str]:
        """Soft-expire due records; protected long-term rows are never touched."""

        rows = await self.db.fetch_all(
            """
            SELECT * FROM memories
            WHERE status = 'active' AND expires_at IS NOT NULL AND expires_at <= ?
            ORDER BY expires_at ASC
            """,
            (datetime.now(UTC).isoformat(),),
        )
        expired: list[str] = []
        for row in rows:
            memory = self._from_row(row)
            if memory.tier == MemoryTier.LONG and memory.confirmed:
                continue
            updated = await self.update(
                memory.id,
                {"status": "expired"},
                actor,
                automatic=True,
            )
            if updated and updated.status == "expired":
                expired.append(memory.id)
        return expired

    async def consolidate(
        self,
        *,
        actor: str = "operator",
        dry_run: bool = True,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        """Plan or apply conservative, model-free memory maintenance.

        Exact short/medium duplicates are soft-consolidated. Frequently recalled,
        important memories can be promoted. Nothing is physically deleted, and
        confirmed long-term records are excluded from autonomous changes.
        """

        expired = [] if dry_run else await self.expire_due(actor=actor)
        records = await self.search(
            "",
            tiers=[MemoryTier.SHORT, MemoryTier.MEDIUM],
            session_id=session_id,
            limit=100,
            include_unconfirmed=True,
        )
        duplicate_groups: dict[str, list[MemoryRecord]] = defaultdict(list)
        for memory in records:
            key = self._normalize_memory(memory.title, memory.content)
            if key:
                duplicate_groups[key].append(memory)

        actions: list[dict[str, Any]] = []
        duplicate_ids: set[str] = set()
        for group in duplicate_groups.values():
            if len(group) < 2:
                continue
            ordered = sorted(
                group,
                key=lambda item: (
                    self._TIER_ORDER[item.tier],
                    item.importance,
                    item.access_count,
                    item.updated_at,
                ),
                reverse=True,
            )
            keeper = ordered[0]
            for duplicate in ordered[1:]:
                duplicate_ids.add(duplicate.id)
                action = {
                    "action": "consolidate_duplicate",
                    "memory_id": duplicate.id,
                    "kept_memory_id": keeper.id,
                }
                actions.append(action)
                if not dry_run:
                    await self.update(
                        duplicate.id,
                        {
                            "status": "consolidated",
                            "supersedes_id": keeper.id,
                        },
                        actor,
                        automatic=True,
                    )

        for memory in records:
            if memory.id in duplicate_ids or not memory.confirmed:
                continue
            target: MemoryTier | None = None
            if (
                memory.tier == MemoryTier.SHORT
                and memory.importance >= 0.7
                and memory.access_count >= 2
            ):
                target = MemoryTier.MEDIUM
            elif (
                memory.tier == MemoryTier.MEDIUM
                and memory.importance >= 0.85
                and memory.access_count >= 3
                and memory.sensitivity == 0
            ):
                target = MemoryTier.LONG
            if target is None:
                continue
            actions.append(
                {
                    "action": "promote",
                    "memory_id": memory.id,
                    "from": memory.tier.value,
                    "to": target.value,
                }
            )
            if not dry_run:
                await self.promote(
                    memory.id,
                    target,
                    actor=actor,
                    reason="retention score threshold",
                    automatic=True,
                )

        await self.db.audit(
            actor,
            "memory.consolidation_planned" if dry_run else "memory.consolidated",
            session_id,
            {"actions": len(actions), "expired": len(expired)},
        )
        return {
            "dry_run": dry_run,
            "session_id": session_id,
            "actions": actions,
            "expired_memory_ids": expired,
            "physical_deletions": 0,
        }

    async def forget(
        self,
        memory_id: str,
        actor: str,
        *,
        reason: str = "",
        automatic: bool = False,
    ) -> bool:
        current = await self.get(memory_id)
        if current is None:
            return False
        if automatic and current.tier == MemoryTier.LONG and current.confirmed:
            await self.db.audit(
                actor,
                "memory.forget_skipped",
                memory_id,
                {"reason": "confirmed_long_term_is_protected"},
            )
            return False
        updated = await self.update(
            memory_id,
            {"status": "forgotten"},
            actor,
            automatic=automatic,
        )
        if updated:
            await self.db.audit(
                actor,
                "memory.forgotten",
                memory_id,
                {"reason": reason, "soft_delete": True, "automatic": automatic},
            )
        return updated is not None and updated.status == "forgotten"

    async def statistics(self) -> dict[str, Any]:
        rows = await self.db.fetch_all(
            """
            SELECT tier, status, confirmed, COUNT(*) AS count
            FROM memories
            GROUP BY tier, status, confirmed
            ORDER BY tier, status, confirmed
            """
        )
        return {
            "memory_model": "three-tier",
            "current_session_id": self._session_id,
            "counts": rows,
        }

    async def history(self, memory_id: str) -> list[dict[str, Any]]:
        """Return the append-only revision trail for a memory."""

        rows = await self.db.fetch_all(
            """
            SELECT id, action, snapshot_json, actor, created_at
            FROM memory_revisions
            WHERE memory_id = ?
            ORDER BY id ASC
            """,
            (memory_id,),
        )
        return [
            {
                "revision_id": int(row["id"]),
                "action": row["action"],
                "snapshot": json.loads(row["snapshot_json"]),
                "actor": row["actor"],
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    async def export(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM memories ORDER BY created_at ASC"
        )
        return [self._from_row(row).model_dump(mode="json") for row in rows]

    async def _ensure_session(self) -> str:
        if self._session_id is None:
            return await self.start_session()
        return self._session_id

    async def _build_session_transcript(
        self, session_id: str
    ) -> dict[str, Any] | None:
        """Build a bounded, deterministic archive without an LLM dependency."""

        rows = await self.db.fetch_all(
            """
            SELECT * FROM memories
            WHERE session_id = ? AND tier = 'short' AND kind = 'episodic'
                  AND status != 'forgotten'
            ORDER BY created_at ASC, id ASC
            """,
            (session_id,),
        )
        exchanges: list[MemoryRecord] = []
        for row in rows:
            memory = self._from_row(row)
            if "conversation" in memory.tags:
                exchanges.append(memory)
        if not exchanges:
            return None

        entries = [
            (
                f"[{memory.created_at.isoformat()}] "
                f"source_memory_id={memory.id}\n{memory.content}"
            )
            for memory in exchanges
        ]
        complete = "\n\n".join(entries)
        truncated = len(complete) > 12000
        if truncated:
            marker = "\n\n[... middle of transcript omitted from this recall archive ...]\n\n"
            head_budget = 5700
            tail_budget = 12000 - head_budget - len(marker)
            complete = complete[:head_budget] + marker + complete[-tail_budget:]
        return {
            "content": complete[:12000],
            "source_memory_ids": [memory.id for memory in exchanges],
            "source_count": len(exchanges),
            "sensitivity": max(memory.sensitivity for memory in exchanges),
            "truncated": truncated,
        }

    @classmethod
    def _default_tier(cls, kind: MemoryKind) -> MemoryTier:
        if kind in {MemoryKind.EPISODIC, MemoryKind.OPERATIONAL}:
            return MemoryTier.MEDIUM
        return MemoryTier.LONG

    @staticmethod
    def _default_importance(kind: MemoryKind) -> float:
        return {
            MemoryKind.CORE: 0.95,
            MemoryKind.BOUNDARY: 0.95,
            MemoryKind.COMMITMENT: 0.85,
            MemoryKind.RELATIONSHIP: 0.8,
            MemoryKind.SEMANTIC: 0.7,
            MemoryKind.EPISODIC: 0.55,
            MemoryKind.OPERATIONAL: 0.45,
        }[kind]

    @classmethod
    def _contains_secret(cls, text: str) -> bool:
        return any(pattern.search(text) for pattern in cls._SECRET_PATTERNS)

    @staticmethod
    def _normalize_memory(title: str, content: str) -> str:
        normalized = "".join(
            character.lower() if character.isalnum() else " "
            for character in f"{title} {content}"
        )
        return " ".join(normalized.split())

    @staticmethod
    def _fts_query(query: str) -> str:
        tokens = [
            "".join(
                character
                for character in token
                if character.isalnum() or character in "_-."
            )
            for token in query.split()
        ]
        tokens = [token for token in tokens if token]
        return " OR ".join(f'"{token}"' for token in tokens[:24])

    @staticmethod
    def _json_safe(value: Any) -> Any:
        return json.loads(json.dumps(value, ensure_ascii=False, default=str))

    @staticmethod
    def _from_row(row: dict[str, Any]) -> MemoryRecord:
        try:
            tags = json.loads(row.get("tags_json") or "[]")
        except (TypeError, ValueError):
            tags = []
        try:
            metadata = json.loads(row.get("metadata_json") or "{}")
        except (TypeError, ValueError):
            metadata = {}
        try:
            tier = MemoryTier(row.get("tier") or "")
        except ValueError:
            tier = MemoryStore._default_tier(MemoryKind(row["kind"]))
        return MemoryRecord(
            id=row["id"],
            kind=MemoryKind(row["kind"]),
            title=row["title"],
            content=row["content"],
            source=row["source"],
            confidence=float(row["confidence"]),
            sensitivity=int(row["sensitivity"]),
            tags=tags if isinstance(tags, list) else [],
            status=row["status"],
            confirmed=bool(row["confirmed"]),
            expires_at=row["expires_at"],
            tier=tier,
            session_id=row.get("session_id"),
            importance=float(row.get("importance", 0.5)),
            metadata=metadata if isinstance(metadata, dict) else {},
            access_count=int(row.get("access_count", 0)),
            last_accessed_at=row.get("last_accessed_at"),
            last_confirmed_at=row.get("last_confirmed_at"),
            protected=bool(row.get("protected", 0)),
            supersedes_id=row.get("supersedes_id"),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
