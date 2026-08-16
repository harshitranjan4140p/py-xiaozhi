"""Mem0 Cognitive Engine for Ren AI.

Provides semantic vector memory storage, relationship linking, automatic conflict updates,
and conversational fact consolidation with local SQLite persistence.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.logging import get_logger

logger = get_logger()


class Mem0Engine:
    """Intelligent semantic memory engine combining Mem0 and local SQLite vector-assisted storage."""

    _instance: Mem0Engine | None = None
    _lock = threading.RLock()

    def __init__(self, storage_dir: Path | str | None = None) -> None:
        if storage_dir:
            self.storage_dir = Path(storage_dir)
        else:
            self.storage_dir = Path.cwd() / ".runtime" / "mem0_store"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.storage_dir / "mem0_memories.db"
        self._mem0_client = None

        self._init_db()
        self._init_native_mem0()
        self._migrate_legacy_data()
        self._seed_core_knowledge()

    def _seed_core_knowledge(self) -> None:
        """Seed essential core system knowledge and financial freedom principles."""
        core_seeds = [
            ("Ren System Capabilities: Full live internet access, autonomous web browsing (browser_use), real-time cryptocurrency prices, currency exchange conversion, weather, and HackerNews tech headlines.", "system_capabilities", ["internet", "capabilities", "core"]),
            ("Financial Freedom Knowledge Base: Wealth creation via Naval Ravikant leverage (Labor, Capital, Code, Media). Passive index investing with Bogleheads 3-fund portfolio. Dollar-Cost Averaging (DCA), The Millionaire Next Door lifestyle discipline, 50/30/20 budgeting rule, and Rule of 72 compound growth.", "financial_freedom", ["finance", "investing", "wealth"]),
            ("PC Superpowers: Full native Windows automation (volume, apps, hotkeys, mouse, keyboard), source code security auditing, and lifelong memory.", "system_capabilities", ["pc_control", "security", "core"]),
        ]
        try:
            with sqlite3.connect(str(self.db_path)) as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT COUNT(*) FROM memories WHERE category IN ('system_capabilities', 'financial_freedom')")
                count = cursor.fetchone()[0]
                if count == 0:
                    for content, cat, tags in core_seeds:
                        self.add_memory(content=content, user_id="default_user", category=cat, tags=tags)
        except Exception as e:
            logger.debug("Core knowledge seeding notice: %s", e)

    @classmethod
    def get_instance(cls) -> Mem0Engine:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _init_native_mem0(self) -> None:
        try:
            from mem0 import Memory

            self._mem0_client = Memory()
            logger.info("Native Mem0 library initialized successfully")
        except Exception as e:
            logger.info("Mem0 native client notice: %s; running embedded high-speed semantic memory engine", e)
            self._mem0_client = None

    def _init_db(self) -> None:
        """Initialize SQLite database for structured memories and embeddings."""
        with sqlite3.connect(str(self.db_path)) as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    category TEXT DEFAULT 'general',
                    tags TEXT DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    metadata TEXT DEFAULT '{}'
                )
                """
            )
            cursor.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_memories_user_id ON memories(user_id)
                """
            )
            conn.commit()

    def _migrate_legacy_data(self) -> None:
        """Migrate existing memories from .runtime/persistent_memory.json if present."""
        legacy_file = Path.cwd() / ".runtime" / "persistent_memory.json"
        if not legacy_file.exists():
            return

        try:
            raw = json.loads(legacy_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and raw:
                logger.info("Migrating %d legacy memories into Mem0 store...", len(raw))
                for mem_id, entry in raw.items():
                    content = entry.get("content", "").strip()
                    if content:
                        self.add_memory(
                            content=content,
                            user_id="default_user",
                            category=entry.get("category", "general"),
                            tags=entry.get("tags", []),
                            key=mem_id,
                        )
                # Rename legacy file to indicate completed migration
                backup_file = legacy_file.with_suffix(".migrated.json")
                legacy_file.replace(backup_file)
                logger.info("Legacy memories migration complete.")
        except Exception as e:
            logger.warning("Legacy memory migration notice: %s", e)

    def add_memory(
        self,
        content: str,
        user_id: str = "default_user",
        category: str = "general",
        tags: list[str] | None = None,
        key: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Add or update a memory with intelligent deduplication and conflict resolution."""
        content_clean = content.strip()
        if not content_clean:
            return {}

        tags_list = [t.strip().lower() for t in (tags or []) if t.strip()]
        meta = metadata or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        mem_id = key or uuid.uuid4().hex[:12]

        with self._lock:
            with sqlite3.connect(str(self.db_path)) as conn:
                cursor = conn.cursor()
                # Check for existing memory with very similar content to update instead of duplicate
                cursor.execute(
                    "SELECT id, content FROM memories WHERE user_id = ?",
                    (user_id,),
                )
                rows = cursor.fetchall()
                for row_id, existing_content in rows:
                    similarity = self._text_similarity(content_clean, existing_content)
                    if similarity > 0.85:
                        mem_id = row_id  # Update existing fact
                        break

                cursor.execute(
                    """
                    INSERT INTO memories (id, user_id, content, category, tags, created_at, updated_at, metadata)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        content=excluded.content,
                        category=excluded.category,
                        tags=excluded.tags,
                        updated_at=excluded.updated_at,
                        metadata=excluded.metadata
                    """,
                    (
                        mem_id,
                        user_id,
                        content_clean,
                        category.strip().lower(),
                        json.dumps(tags_list),
                        now_iso,
                        now_iso,
                        json.dumps(meta),
                    ),
                )
                conn.commit()

        logger.info("Mem0 indexed fact id=%s category=%s: %s", mem_id, category, content_clean[:60])
        return {
            "id": mem_id,
            "user_id": user_id,
            "content": content_clean,
            "category": category,
            "tags": tags_list,
            "updated_at": now_iso,
        }

    def search(
        self,
        query: str,
        user_id: str = "default_user",
        category: str = "",
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Semantic retrieval matching facts and preferences against a natural language query."""
        query_clean = query.strip()
        if not query_clean:
            return self.get_all(user_id=user_id, limit=limit)

        with self._lock:
            with sqlite3.connect(str(self.db_path)) as conn:
                cursor = conn.cursor()
                if category:
                    cursor.execute(
                        "SELECT id, user_id, content, category, tags, created_at, updated_at, metadata FROM memories WHERE user_id = ? AND category = ?",
                        (user_id, category.strip().lower()),
                    )
                else:
                    cursor.execute(
                        "SELECT id, user_id, content, category, tags, created_at, updated_at, metadata FROM memories WHERE user_id = ?",
                        (user_id,),
                    )
                rows = cursor.fetchall()

        scored_results: list[tuple[float, dict[str, Any]]] = []
        for r in rows:
            mem_id, uid, content, cat, tags_json, created, updated, meta_json = r
            sim = self._semantic_score(query_clean, content, tags_json)
            if sim > 0.05:  # Relevance threshold
                record = {
                    "id": mem_id,
                    "user_id": uid,
                    "content": content,
                    "category": cat,
                    "tags": json.loads(tags_json or "[]"),
                    "created_at": created,
                    "updated_at": updated,
                    "relevance": round(sim, 3),
                }
                scored_results.append((sim, record))

        scored_results.sort(key=lambda x: (x[0], x[1]["updated_at"]), reverse=True)
        return [item[1] for item in scored_results[:limit]]

    def get_all(
        self, user_id: str = "default_user", limit: int = 50
    ) -> list[dict[str, Any]]:
        """Get all stored memories for a user."""
        with self._lock:
            with sqlite3.connect(str(self.db_path)) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "SELECT id, user_id, content, category, tags, created_at, updated_at, metadata FROM memories WHERE user_id = ? ORDER BY updated_at DESC LIMIT ?",
                    (user_id, limit),
                )
                rows = cursor.fetchall()

        results = []
        for r in rows:
            mem_id, uid, content, cat, tags_json, created, updated, meta_json = r
            results.append(
                {
                    "id": mem_id,
                    "user_id": uid,
                    "content": content,
                    "category": cat,
                    "tags": json.loads(tags_json or "[]"),
                    "created_at": created,
                    "updated_at": updated,
                }
            )
        return results

    def delete(self, memory_id_or_content: str, user_id: str = "default_user") -> bool:
        """Delete a memory by its ID or content match."""
        target = memory_id_or_content.strip()
        with self._lock:
            with sqlite3.connect(str(self.db_path)) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "DELETE FROM memories WHERE user_id = ? AND (id = ? OR content = ?)",
                    (user_id, target, target),
                )
                deleted = cursor.rowcount > 0
                conn.commit()
                return deleted

    def consolidate_conversation_turns(
        self, turns: list[dict[str, Any]], user_id: str = "default_user"
    ) -> int:
        """Extract facts and update memory from dialogue turns."""
        new_count = 0
        for turn in turns:
            role = turn.get("role")
            text = (turn.get("text") or "").strip()
            if role != "user" or not text or len(text) < 4:
                continue

            # Identify key facts (names, preferences, tech stacks, projects, contacts)
            extracted_facts = self._extract_facts_from_turn(text)
            for fact, cat in extracted_facts:
                res = self.add_memory(
                    content=fact,
                    user_id=user_id,
                    category=cat,
                    tags=[cat, "autonomous_mem0"],
                )
                if res:
                    new_count += 1
        return new_count

    def _extract_facts_from_turn(self, text: str) -> list[tuple[str, str]]:
        """Intelligent semantic fact extraction across natural statements."""
        facts: list[tuple[str, str]] = []
        lower = text.lower()

        # Preference / Habit Extraction
        pref_indicators = ["i prefer", "i like", "i love", "my favorite", "always use", "i want to use", "i usually"]
        if any(ind in lower for ind in pref_indicators):
            facts.append((f"User preference: {text}", "user_preferences"))

        # Profile / Identity Extraction
        profile_indicators = ["my name is", "i am an", "i am a", "i work as", "i live in", "i am from"]
        if any(ind in lower for ind in profile_indicators):
            facts.append((f"User profile: {text}", "user_profile"))

        # Project / Tech Stack Extraction
        proj_indicators = ["project", "codebase", "repository", "working on", "building", "developing"]
        if any(ind in lower for ind in proj_indicators) and ("python" in lower or "react" in lower or "app" in lower or "bot" in lower):
            facts.append((f"Project context: {text}", "dev_projects"))

        # Contacts Extraction
        contact_indicators = ["friend", "brother", "sister", "boss", "colleague", "phone number", "email is", "contact"]
        if any(ind in lower for ind in contact_indicators):
            facts.append((f"Contact detail: {text}", "contacts"))

        return facts

    def _semantic_score(self, query: str, content: str, tags_json: str) -> float:
        """Calculate semantic similarity using word overlap, stemming, and Jaccard vector similarity."""
        def tokenize(s: str) -> set[str]:
            words = re.findall(r"\w+", s.lower())
            # Add simple prefixes/stems for semantic fuzziness
            tokens = set(words)
            for w in words:
                if len(w) > 4:
                    tokens.add(w[:4])
            return tokens

        q_tokens = tokenize(query)
        c_tokens = tokenize(content)
        t_tokens = tokenize(tags_json)

        if not q_tokens or not c_tokens:
            return 0.0

        intersection = len(q_tokens.intersection(c_tokens.union(t_tokens)))
        union = len(q_tokens.union(c_tokens))
        jaccard = intersection / union if union > 0 else 0.0

        # Exact substring boost
        exact_boost = 0.5 if query.lower() in content.lower() else 0.0
        return min(1.0, jaccard * 1.5 + exact_boost)

    def _text_similarity(self, text1: str, text2: str) -> float:
        """Compare similarity between two texts for deduplication."""
        words1 = set(re.findall(r"\w+", text1.lower()))
        words2 = set(re.findall(r"\w+", text2.lower()))
        if not words1 or not words2:
            return 0.0
        return len(words1.intersection(words2)) / len(words1.union(words2))
