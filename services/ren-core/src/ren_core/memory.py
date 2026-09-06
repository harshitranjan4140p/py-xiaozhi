from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any
from uuid import uuid4

from .database import Database
from .models import MemoryCreate, MemoryKind, MemoryRecord, MemoryScope, MemoryTier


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
    _QUERY_STOP_WORDS = {
        "a", "about", "an", "and", "are", "as", "at", "be", "did", "do",
        "does", "for", "from", "has", "have", "how", "i", "in", "is", "it",
        "me", "my", "of", "on", "or", "our", "please", "ren", "that", "the",
        "their", "this", "to", "user", "was", "we", "what", "when", "where",
        "which", "who", "why", "with", "you", "your",
    }
    _SCOPE_BY_KIND = {
        MemoryKind.CORE: MemoryScope.PROFILE,
        MemoryKind.RELATIONSHIP: MemoryScope.PROFILE,
        MemoryKind.BOUNDARY: MemoryScope.PROFILE,
        MemoryKind.SEMANTIC: MemoryScope.KNOWLEDGE,
        MemoryKind.EPISODIC: MemoryScope.EPISODE,
        MemoryKind.OPERATIONAL: MemoryScope.PROCEDURE,
        MemoryKind.COMMITMENT: MemoryScope.COMMITMENT,
    }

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
        exchange = await self.add(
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
        try:
            await self.learn_from_explicit_user_text(
                user_text, source=source, sensitivity=sensitivity
            )
        except Exception as exc:
            # Transcript durability must never depend on optional reflection.
            await self.db.audit(
                "memory-growth",
                "memory.explicit_learning_failed",
                exchange.id,
                {"error": str(exc), "source": source},
            )
        return exchange

    async def learn_from_explicit_user_text(
        self,
        user_text: str,
        *,
        source: str = "conversation",
        sensitivity: int = 0,
    ) -> list[MemoryRecord]:
        """Learn only high-signal facts the user stated explicitly.

        This is deterministic, evidence-preserving reflection rather than model
        self-training. It avoids inventing implications, stores the user's exact
        words as evidence, and routes every change through versioned memory slots.
        """

        if sensitivity >= 2 or self._contains_secret(user_text):
            return []
        statements = [
            " ".join(value.split())
            for value in re.split(r"(?:[.!?]+\s+|\r?\n+)", user_text.strip())
            if value.strip()
        ][:12]
        learned: list[MemoryRecord] = []
        for statement in statements:
            if len(statement) < 4 or len(learned) >= 3:
                continue
            category: str | None = None
            fact = statement
            memory_key: str | None = None
            kind = MemoryKind.SEMANTIC
            tier = MemoryTier.MEDIUM
            importance = 0.68

            match = re.match(
                r"^(?:please\s+)?remember(?:\s+that)?\s+(.+)$",
                statement,
                re.IGNORECASE,
            )
            if match:
                category = "explicit-request"
                fact = match.group(1).strip()
                tier = MemoryTier.LONG
                importance = 0.90
            else:
                match = re.match(r"^(?:please\s+)?call\s+me\s+(.+)$", statement, re.IGNORECASE)
                if match:
                    category = "preferred-name"
                    fact = match.group(1).strip().rstrip(".!?").strip()
                    memory_key = "identity.preferred_name"
                    kind = MemoryKind.RELATIONSHIP
                    tier = MemoryTier.LONG
                    importance = 0.95
                else:
                    match = re.match(r"^my\s+name\s+is\s+(.+)$", statement, re.IGNORECASE)
                    if match:
                        category = "name"
                        fact = match.group(1).strip().rstrip(".!?").strip()
                        memory_key = "identity.name"
                        kind = MemoryKind.RELATIONSHIP
                        tier = MemoryTier.LONG
                        importance = 0.95
                    else:
                        match = re.match(
                            r"^i\s+(prefer|like|love|dislike|hate)\s+(.+)$",
                            statement,
                            re.IGNORECASE,
                        )
                        if match:
                            category = "preference"
                            fact = statement
                            kind = MemoryKind.RELATIONSHIP

            if category is None:
                project_match = re.match(
                    r"^my\s+(?:current\s+)?project\s+(?:is\s+(?:called|named)|is)\s+(.+)$",
                    statement,
                    re.IGNORECASE,
                ) or re.match(
                    r"^i(?:\s+am|'m)\s+(?:currently\s+)?(?:working\s+on|building|developing)\s+(.+)$",
                    statement,
                    re.IGNORECASE,
                ) or re.match(
                    r"^i(?:\s+am|'m)\s+(?:currently\s+)?(?:making|creating)\s+(?:a\s+|the\s+|my\s+)?project(?:\s+(?:called|named))?\s+(.+)$",
                    statement,
                    re.IGNORECASE,
                )
                if project_match:
                    category = "project-state"
                    fact = statement
                    tier = MemoryTier.MEDIUM
                    importance = 0.78

            if category is None or len(fact) > 800 or self._contains_secret(fact):
                continue
            if memory_key is None:
                normalized = self._normalize_memory("", fact)
                digest = sha256(normalized.encode("utf-8")).hexdigest()[:16]
                memory_key = f"learned.{category}.{digest}"
            title = {
                "explicit-request": "User asked Ren to remember",
                "preferred-name": "User's preferred name",
                "name": "User's name",
                "preference": "Explicit user preference",
                "project-state": "User's active project",
            }[category]
            record = await self.remember(
                MemoryCreate(
                    kind=kind,
                    tier=tier,
                    title=title,
                    content=fact,
                    source=source,
                    confidence=1.0,
                    sensitivity=sensitivity,
                    importance=importance,
                    tags=["auto-learned", "explicit-user-evidence", category],
                    confirmed=True,
                    metadata={
                        "learned_by": "explicit-conversation-reflection",
                        "learning_policy": "exact-user-evidence-v1",
                    },
                ),
                actor="memory-growth",
                subject="user",
                memory_key=memory_key,
                evidence=[f"User said: {statement}"],
            )
            learned.append(record)
        return learned

    async def record_task_outcome(
        self,
        *,
        job_id: str,
        goal: str,
        state: str,
        progress: str = "",
        result: dict[str, Any] | None = None,
        error: str | None = None,
        source: str = "operator",
    ) -> MemoryRecord | None:
        """Keep reported outcomes distinct from server-checked artifact evidence."""

        if state not in {"completed", "failed"}:
            return None
        result_text = json.dumps(result or {}, ensure_ascii=False, default=str)
        combined = f"{goal}\n{progress}\n{result_text}\n{error or ''}"
        if self._contains_secret(combined):
            await self.db.audit(
                "memory-growth", "memory.task_learning_skipped", job_id,
                {"reason": "sensitive_content", "state": state},
            )
            return None
        goal_normalized = self._normalize_memory("", goal)
        digest = sha256(goal_normalized.encode("utf-8")).hexdigest()[:16]
        success = state == "completed"
        verification_row = await self.db.fetch_one(
            "SELECT payload_json FROM job_events WHERE job_id=? "
            "AND event_type='completion_verification' ORDER BY id DESC LIMIT 1",
            (job_id,),
        )
        verification = json.loads(verification_row["payload_json"]) if verification_row else {}
        checked = success and verification.get("status") == "passed"
        detail = progress.strip()
        if success and result:
            detail = f"{detail}\nOperator-reported result: {result_text}".strip()
        elif not success:
            detail = f"{detail}\nReported failure: {error or 'unspecified'}".strip()
        if checked:
            detail += "\nServer verification covers declared workspace checks only, not the entire workflow."
        return await self.remember(
            MemoryCreate(
                kind=MemoryKind.OPERATIONAL,
                tier=MemoryTier.MEDIUM,
                title=("Checked task output: " if checked else "Reported task outcome: ")
                + " ".join(goal.split())[:120],
                content=f"Goal: {goal[:1600]}\nOutcome: {detail[:8000]}",
                source=f"job:{source}",
                confidence=0.9 if checked else 0.6,
                importance=0.76 if success else 0.82,
                tags=["auto-learned", "task-outcome", state],
                confirmed=checked,
                metadata={
                    "learned_by": "checked-task-output" if checked else "reported-task-outcome",
                    "verification_status": "passed" if checked else "unverified",
                    "verification_scope": verification.get("scope", "operator_report"),
                    "job_id": job_id,
                    "outcome_state": state,
                },
            ),
            actor="memory-growth",
            subject="ren-workflow",
            memory_key=f"task-outcome.{digest}",
            evidence=[f"Durable job {job_id} ended as {state}."],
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

    async def remember(
        self,
        create: MemoryCreate,
        *,
        actor: str,
        memory_key: str | None = None,
        subject: str = "user",
        replaces_memory_id: str | None = None,
        evidence: list[str] | None = None,
    ) -> MemoryRecord:
        """Store a fact in a stable slot and retain any contradicted version.

        A ``memory_key`` identifies a durable fact such as ``user.favorite_tea``.
        Saving a different value to the same subject/key supersedes the old row,
        but never deletes it or its revision trail. Repeating the same value
        reinforces the existing record instead of creating transcript noise.
        """

        if create.sensitivity >= 2 or self._contains_secret(
            f"{create.title}\n{create.content}"
        ):
            raise ValueError("sensitive credentials or financial data cannot be remembered")

        clean_subject = " ".join(subject.strip().split())[:120] or "user"
        clean_key = self._normalize_key(memory_key or "") or None
        metadata = dict(create.metadata)
        metadata["subject"] = clean_subject
        if clean_key:
            metadata["memory_key"] = clean_key
        if evidence:
            metadata["evidence"] = self._merge_evidence(
                metadata.get("evidence"), evidence
            )
        create = create.model_copy(update={"metadata": metadata})

        previous = (
            await self.get(replaces_memory_id)
            if replaces_memory_id
            else await self._find_active_slot(clean_subject, clean_key)
        )
        if replaces_memory_id and previous is None:
            raise KeyError(replaces_memory_id)

        if previous and self._normalize_memory(previous.title, previous.content) == self._normalize_memory(
            create.title, create.content
        ):
            previous_metadata = dict(previous.metadata)
            previous_metadata["subject"] = clean_subject
            if clean_key:
                previous_metadata["memory_key"] = clean_key
            if evidence:
                previous_metadata["evidence"] = self._merge_evidence(
                    previous_metadata.get("evidence"), evidence
                )
            reinforced = await self.update(
                previous.id,
                {
                    "metadata": previous_metadata,
                    "confidence": max(previous.confidence, create.confidence),
                    "importance": min(1.0, max(previous.importance, create.importance or 0.5) + 0.03),
                    "confirmed": previous.confirmed or create.confirmed,
                },
                actor,
                revision_action="reinforced",
            )
            if reinforced is None:
                raise KeyError(previous.id)
            await self.db.audit(
                actor,
                "memory.reinforced",
                reinforced.id,
                {"memory_key": clean_key, "subject": clean_subject},
            )
            return reinforced

        remembered = await self.add(create, actor=actor)
        if previous is None:
            return remembered

        linked = await self.update(
            remembered.id,
            {"supersedes_id": previous.id},
            actor,
            revision_action="supersession-linked",
        )
        previous_metadata = dict(previous.metadata)
        previous_metadata["superseded_by_id"] = remembered.id
        previous_metadata["superseded_reason"] = "newer value for the same memory slot"
        await self.update(
            previous.id,
            {"status": "superseded", "metadata": previous_metadata},
            actor,
            revision_action="superseded",
        )
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            """
            INSERT OR IGNORE INTO memory_links(
                from_memory_id, to_memory_id, relation, actor, created_at
            ) VALUES (?, ?, 'supersedes', ?, ?)
            """,
            (remembered.id, previous.id, actor, now),
        )
        await self.db.audit(
            actor,
            "memory.superseded",
            previous.id,
            {"superseded_by_id": remembered.id, "memory_key": clean_key},
        )
        return linked or remembered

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
        tags: list[str] | None = None,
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
        if tags:
            tag_clauses = []
            for tag in tags:
                escaped = json.dumps(tag)[1:-1]
                tag_clauses.append("m.tags_json LIKE ?")
                parameters.append(f'%"{escaped}"%')
            clauses.append("(" + " OR ".join(tag_clauses) + ")")

        if query.strip():
            safe_query = self._fts_query(query)
            if not safe_query:
                return []
            sql = f"""
                SELECT m.*, bm25(memories_fts) AS fts_rank
                FROM memories_fts f
                JOIN memories m ON m.id = f.memory_id
                WHERE memories_fts MATCH ? AND {' AND '.join(clauses)}
                ORDER BY bm25(memories_fts), m.importance DESC,
                         m.confidence DESC, m.updated_at DESC
                LIMIT ?
            """
            parameters = [safe_query, *parameters, min(200, max(limit * 6, 24))]
        else:
            sql = f"""
                SELECT m.* FROM memories m
                WHERE {' AND '.join(clauses)}
                ORDER BY m.importance DESC, m.updated_at DESC LIMIT ?
            """
            parameters.append(limit)

        rows = await self.db.fetch_all(sql, parameters)
        records = [self._from_row(row) for row in rows]
        if query.strip():
            indexed = list(enumerate(records))
            indexed.sort(
                key=lambda item: self._retrieval_score(
                    item[1], query, result_rank=item[0]
                ),
                reverse=True,
            )
            records = [memory for _, memory in indexed]
        return records[:limit]

    async def context(
        self,
        query: str,
        limit: int = 6,
        session_id: str | None = None,
        max_chars: int = 12000,
    ) -> dict[str, Any]:
        """Return a bounded, balanced packet across Ren's structured memory views."""

        limit = max(1, min(int(limit), 24))
        max_chars = max(2000, min(int(max_chars), 30000))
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
        profile = await self.search(
            "",
            kinds=[
                MemoryKind.CORE,
                MemoryKind.BOUNDARY,
                MemoryKind.RELATIONSHIP,
            ],
            tiers=[MemoryTier.LONG],
            limit=max(2, limit),
        )
        commitments = await self.search(
            "", kinds=[MemoryKind.COMMITMENT], limit=max(2, limit)
        )
        procedures = await self.search(
            "", kinds=[MemoryKind.OPERATIONAL], limit=max(2, limit)
        )
        knowledge = await self.search(
            "", kinds=[MemoryKind.SEMANTIC], limit=max(2, limit)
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
                    ("profile_anchor", profile),
                    ("active_commitment", commitments),
                    ("proven_workflow", procedures),
                    ("knowledge", knowledge),
                    ("recent_episode", episodes),
                ]
            )
        else:
            buckets.extend(
                [
                    ("current_session", short),
                    ("profile_anchor", profile),
                    ("active_commitment", commitments),
                    ("proven_workflow", procedures),
                    ("knowledge", knowledge),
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

        context_memories: list[dict[str, Any]] = []
        view_ids: dict[str, list[str]] = {scope.value: [] for scope in MemoryScope}
        remaining_chars = max_chars
        per_item_cap = max(500, min(2200, max_chars // max(1, len(selected))))
        for memory, reason in selected:
            if remaining_chars <= 0:
                break
            content = self._bounded_content(
                memory.content, query, min(per_item_cap, remaining_chars)
            )
            scope = self._SCOPE_BY_KIND[memory.kind]
            item = {
                "id": memory.id,
                "tier": memory.tier.value,
                "scope": scope.value,
                "kind": memory.kind.value,
                "title": memory.title,
                "content": content,
                "content_truncated": content != memory.content,
                "confidence": memory.confidence,
                "importance": memory.importance,
                "reason": reason,
                "source": memory.source,
                "subject": str(memory.metadata.get("subject") or "user"),
                "memory_key": memory.metadata.get("memory_key"),
                "evidence": memory.metadata.get("evidence", []),
                "supersedes_id": memory.supersedes_id,
                "updated_at": memory.updated_at.isoformat(),
            }
            context_memories.append(item)
            view_ids[scope.value].append(memory.id)
            remaining_chars -= len(content)

        if context_memories:
            now = datetime.now(UTC).isoformat()
            recalled_ids = [item["id"] for item in context_memories]
            placeholders = ",".join("?" for _ in recalled_ids)
            await self.db.execute(
                f"""
                UPDATE memories
                SET access_count = access_count + 1, last_accessed_at = ?
                WHERE id IN ({placeholders})
                """,
                (now, *recalled_ids),
            )

        return {
            "query": query,
            "session_id": active_session,
            "memory_model": "structured-three-tier-v3",
            "views": view_ids,
            "context_budget": {
                "max_chars": max_chars,
                "used_chars": max_chars - remaining_chars,
                "selected": len(context_memories),
            },
            "memories": context_memories,
        }

    async def update(
        self,
        memory_id: str,
        updates: dict[str, Any],
        actor: str,
        *,
        automatic: bool = False,
        revision_action: str = "updated",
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
                    revision_action,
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
        feedback = await self.db.fetch_one(
            "SELECT COUNT(*) AS count, COALESCE(SUM(helpful), 0) AS helpful FROM memory_feedback"
        )
        links = await self.db.fetch_one(
            "SELECT COUNT(*) AS count FROM memory_links"
        )
        learned = await self.db.fetch_one(
            "SELECT COUNT(*) AS count FROM memories "
            "WHERE status='active' AND tags_json LIKE '%auto-learned%'"
        )
        scopes: dict[str, int] = {scope.value: 0 for scope in MemoryScope}
        scope_rows = await self.db.fetch_all(
            """
            SELECT kind, COUNT(*) AS count FROM memories
            WHERE status = 'active' AND (expires_at IS NULL OR expires_at > ?)
            GROUP BY kind
            """,
            (datetime.now(UTC).isoformat(),),
        )
        for row in scope_rows:
            try:
                scopes[self._SCOPE_BY_KIND[MemoryKind(row["kind"])].value] += int(
                    row["count"]
                )
            except ValueError:
                continue
        return {
            "memory_model": "structured-three-tier-v3",
            "current_session_id": self._session_id,
            "counts": rows,
            "scopes": scopes,
            "feedback": feedback or {"count": 0, "helpful": 0},
            "lineage_links": int((links or {}).get("count", 0)),
            "growth": {
                "model": "evidence-preserving-reflection-v1",
                "active_learned_memories": int((learned or {}).get("count", 0)),
                "self_modifying_code": False,
                "reversible": True,
            },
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

    async def lineage(self, memory_id: str) -> list[dict[str, Any]]:
        """Return contradiction/provenance links touching a memory."""

        return await self.db.fetch_all(
            """
            SELECT id, from_memory_id, to_memory_id, relation, actor, created_at
            FROM memory_links
            WHERE from_memory_id = ? OR to_memory_id = ?
            ORDER BY id ASC
            """,
            (memory_id, memory_id),
        )

    async def restore(
        self,
        memory_id: str,
        revision_id: int,
        *,
        actor: str,
        reason: str = "",
    ) -> MemoryRecord:
        """Restore a historical snapshot while retaining the newer revisions."""

        current = await self.get(memory_id)
        if current is None:
            raise KeyError(memory_id)
        row = await self.db.fetch_one(
            """
            SELECT snapshot_json FROM memory_revisions
            WHERE memory_id = ? AND id = ?
            """,
            (memory_id, int(revision_id)),
        )
        if row is None:
            raise KeyError(f"revision {revision_id}")
        snapshot = json.loads(row["snapshot_json"])
        restored_fields = {
            key: snapshot[key]
            for key in {
                "title", "content", "confidence", "sensitivity", "tags",
                "confirmed", "expires_at", "tier", "session_id", "importance",
                "metadata", "protected", "supersedes_id",
            }
            if key in snapshot
        }
        restored_fields["status"] = "active"
        metadata = dict(restored_fields.get("metadata") or {})
        replacement_id = current.metadata.get("superseded_by_id")
        metadata.pop("superseded_by_id", None)
        metadata.pop("superseded_reason", None)
        restored_fields["metadata"] = metadata

        if replacement_id:
            replacement = await self.get(str(replacement_id))
            if replacement and replacement.status == "active":
                replacement_metadata = dict(replacement.metadata)
                replacement_metadata["superseded_by_id"] = memory_id
                await self.update(
                    replacement.id,
                    {"status": "superseded", "metadata": replacement_metadata},
                    actor,
                    revision_action="superseded-by-restore",
                )
                await self.db.execute(
                    """
                    INSERT OR IGNORE INTO memory_links(
                        from_memory_id, to_memory_id, relation, actor, created_at
                    ) VALUES (?, ?, 'restores', ?, ?)
                    """,
                    (memory_id, replacement.id, actor, datetime.now(UTC).isoformat()),
                )

        restored = await self.update(
            memory_id,
            restored_fields,
            actor,
            revision_action="restored",
        )
        if restored is None:
            raise KeyError(memory_id)
        await self.db.audit(
            actor,
            "memory.restored",
            memory_id,
            {"revision_id": int(revision_id), "reason": reason},
        )
        return restored

    async def feedback(
        self,
        memory_id: str,
        *,
        helpful: bool,
        actor: str,
        note: str = "",
        correction: str | None = None,
    ) -> dict[str, Any]:
        """Record recall quality and optionally create a correction with lineage."""

        current = await self.get(memory_id)
        if current is None:
            raise KeyError(memory_id)
        clean_note = " ".join(note.strip().split())[:1000]
        await self.db.execute(
            """
            INSERT INTO memory_feedback(memory_id, helpful, note, actor, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                memory_id,
                1 if helpful else -1,
                clean_note,
                actor,
                datetime.now(UTC).isoformat(),
            ),
        )
        new_importance = min(
            1.0,
            max(0.05, current.importance + (0.04 if helpful else -0.08)),
        )
        await self.update(
            memory_id,
            {"importance": new_importance},
            actor,
            revision_action="feedback",
        )
        corrected: MemoryRecord | None = None
        clean_correction = (correction or "").strip()
        if clean_correction:
            corrected = await self.remember(
                MemoryCreate(
                    kind=current.kind,
                    tier=current.tier,
                    title=current.title,
                    content=clean_correction,
                    source=f"correction:{actor}",
                    confidence=1.0,
                    sensitivity=current.sensitivity,
                    tags=current.tags,
                    confirmed=True,
                    importance=max(current.importance, 0.8),
                    metadata=current.metadata,
                ),
                actor=actor,
                memory_key=str(current.metadata.get("memory_key") or "") or None,
                subject=str(current.metadata.get("subject") or "user"),
                replaces_memory_id=current.id,
                evidence=[clean_note] if clean_note else ["explicit correction"],
            )
        await self.db.audit(
            actor,
            "memory.feedback",
            memory_id,
            {"helpful": helpful, "corrected_memory_id": corrected.id if corrected else None},
        )
        return {
            "memory_id": memory_id,
            "helpful": helpful,
            "importance": new_importance,
            "corrected_memory_id": corrected.id if corrected else None,
        }

    async def profile(self, limit: int = 50) -> dict[str, Any]:
        records = await self.search(
            "",
            kinds=[MemoryKind.CORE, MemoryKind.RELATIONSHIP, MemoryKind.BOUNDARY],
            tiers=[MemoryTier.LONG],
            limit=max(1, min(int(limit), 100)),
        )
        return {
            "scope": MemoryScope.PROFILE.value,
            "memories": [self._memory_view(memory) for memory in records],
        }

    async def timeline(
        self, query: str = "", *, limit: int = 30
    ) -> dict[str, Any]:
        records = await self.search(
            query,
            kinds=[MemoryKind.EPISODIC, MemoryKind.COMMITMENT],
            limit=max(1, min(int(limit), 100)),
        )
        records.sort(key=lambda memory: memory.created_at, reverse=True)
        return {
            "query": query,
            "memories": [self._memory_view(memory) for memory in records],
        }

    async def export(self) -> list[dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM memories ORDER BY created_at ASC"
        )
        return [self._from_row(row).model_dump(mode="json") for row in rows]

    async def _find_active_slot(
        self, subject: str, memory_key: str | None
    ) -> MemoryRecord | None:
        if not memory_key:
            return None
        rows = await self.db.fetch_all(
            "SELECT * FROM memories WHERE status = 'active' ORDER BY updated_at DESC"
        )
        for row in rows:
            memory = self._from_row(row)
            if (
                str(memory.metadata.get("subject") or "user").casefold()
                == subject.casefold()
                and self._normalize_key(str(memory.metadata.get("memory_key") or ""))
                == memory_key
            ):
                return memory
        return None

    @classmethod
    def _query_terms(cls, query: str) -> list[str]:
        raw = re.findall(r"[\w.-]+", query.casefold(), flags=re.UNICODE)
        meaningful = [token for token in raw if token not in cls._QUERY_STOP_WORDS]
        return (meaningful or raw)[:24]

    @classmethod
    def _retrieval_score(
        cls, memory: MemoryRecord, query: str, *, result_rank: int
    ) -> float:
        terms = cls._query_terms(query)
        title = cls._normalize_memory(memory.title, "")
        content = cls._normalize_memory("", memory.content)
        tags = cls._normalize_memory(" ".join(memory.tags), "")
        title_hits = sum(1 for term in terms if term in title)
        tag_hits = sum(1 for term in terms if term in tags)
        content_hits = sum(1 for term in terms if term in content)
        coverage = len(
            {term for term in terms if term in title or term in tags or term in content}
        ) / max(1, len(terms))
        normalized_query = cls._normalize_memory(query, "")
        exact = 1.0 if normalized_query and normalized_query in f"{title} {content}" else 0.0
        age_days = max(
            0.0,
            (datetime.now(UTC) - memory.updated_at).total_seconds() / 86400,
        )
        recency = 1.0 / (1.0 + age_days / 30.0)
        tier_bonus = {
            MemoryTier.SHORT: 0.15,
            MemoryTier.MEDIUM: 0.25,
            MemoryTier.LONG: 0.4,
        }[memory.tier]
        return (
            coverage * 5.0
            + title_hits * 1.8
            + tag_hits * 1.2
            + content_hits * 0.45
            + exact * 2.0
            + memory.importance * 1.8
            + memory.confidence * 0.8
            + tier_bonus
            + recency * 0.4
            + 1.0 / (1.0 + result_rank)
        )

    @classmethod
    def _bounded_content(cls, content: str, query: str, limit: int) -> str:
        if len(content) <= limit:
            return content
        marker = "\n[…memory excerpt…]\n"
        terms = cls._query_terms(query)
        lower = content.casefold()
        positions = [lower.find(term) for term in terms if lower.find(term) >= 0]
        if positions:
            center = min(positions)
            start = max(0, center - limit // 3)
            end = min(len(content), start + limit - len(marker))
            prefix = marker if start > 0 else ""
            suffix = marker if end < len(content) else ""
            return (prefix + content[start:end] + suffix)[:limit]
        head = max(1, (limit - len(marker)) // 2)
        tail = max(1, limit - len(marker) - head)
        return content[:head] + marker + content[-tail:]

    @classmethod
    def _memory_view(cls, memory: MemoryRecord) -> dict[str, Any]:
        return {
            **memory.model_dump(mode="json"),
            "scope": cls._SCOPE_BY_KIND[memory.kind].value,
            "subject": str(memory.metadata.get("subject") or "user"),
            "memory_key": memory.metadata.get("memory_key"),
            "evidence": memory.metadata.get("evidence", []),
        }

    @staticmethod
    def _normalize_key(value: str) -> str:
        return ".".join(re.findall(r"[\w-]+", value.casefold(), flags=re.UNICODE))[:200]

    @staticmethod
    def _merge_evidence(existing: Any, incoming: list[str]) -> list[str]:
        values = existing if isinstance(existing, list) else []
        merged: list[str] = []
        for value in [*values, *incoming]:
            clean = " ".join(str(value).strip().split())[:1000]
            if clean and clean not in merged:
                merged.append(clean)
        return merged[-20:]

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
        tokens = MemoryStore._query_terms(query)
        return " OR ".join(
            f'"{token}"*' if len(token) >= 3 else f'"{token}"'
            for token in tokens
        )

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
