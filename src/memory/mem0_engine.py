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
    # Class-level embedding model cache: loaded once on first semantic search, then reused.
    # Avoids the ~500ms SentenceTransformer load penalty on every search call.
    _embedding_model: Any = None
    _embedding_model_lock = threading.Lock()

    @classmethod
    def _get_embedding_model(cls) -> Any:
        """Lazy-load and cache the sentence-transformers model (all-MiniLM-L6-v2, 22MB).

        Thread-safe: uses a lock so concurrent first-search calls don't double-load.
        Raises ImportError if sentence-transformers is not installed (triggers Jaccard fallback).
        """
        if cls._embedding_model is None:
            with cls._embedding_model_lock:
                if cls._embedding_model is None:  # double-checked locking
                    from sentence_transformers import SentenceTransformer  # type: ignore
                    logger.info(
                        "[Mem0] Loading sentence embedding model all-MiniLM-L6-v2 "
                        "for semantic memory search (first call only)..."
                    )
                    cls._embedding_model = SentenceTransformer("all-MiniLM-L6-v2")
                    logger.info("[Mem0] Embedding model ready.")
        return cls._embedding_model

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
        """Seed comprehensive core system capabilities, financial freedom mastery, and developer knowledge."""
        core_seeds = [
            # 1. System Capabilities & Internet
            (
                "Ren AI System Capabilities: I have full live internet access, autonomous multi-step web browsing (browser_use in Brave), real-time cryptocurrency prices, live FX currency conversions, English dictionary definitions, and HackerNews tech headlines. All these tools run natively under FastMCP.",
                "system_capabilities",
                ["internet", "capabilities", "tools", "fastmcp", "browsing"],
                "seed_capabilities_internet",
            ),
            (
                "Ren AI Desktop Superpowers: I have full Windows OS control, including master and per-app audio volume control (Spotify, Discord, Brave, Games), window management, hotkeys (Win+D, Alt+Tab, Ctrl+C/V), keyboard typing, mouse clicks, and OmniParser visual screen grounding.",
                "system_capabilities",
                ["pc_control", "windows", "desktop", "omniparser", "audio"],
                "seed_capabilities_desktop",
            ),
            (
                "Ren AI Security & Code Auditing: I have automated defensive security scanning to detect exposed API keys (OpenAI, AWS, GitHub), SQL injection vectors, dangerous eval/exec, and XSS risks in source code, as well as SSL certificate and security header auditing for websites.",
                "system_capabilities",
                ["security", "code_audit", "vulnerability", "ssl"],
                "seed_capabilities_security",
            ),
            (
                "Ren AI File Operations: I have instant disk-wide search via Everything search, file reading, code writing, and automatic folder compression/zipping for WhatsApp Web sharing.",
                "system_capabilities",
                ["files", "search", "everything", "whatsapp"],
                "seed_capabilities_files",
            ),
            # 2. Financial Freedom Mastery
            (
                "Financial Freedom - Leverage & Specific Knowledge: Wealth is created by combining specific knowledge with leverage (Naval Ravikant). The 4 forms of leverage are Labor (people), Capital (money), Code (software that works 24/7), and Media (content with zero marginal cost of reproduction). Focus on permissionless leverage (code & media) to productize yourself.",
                "financial_freedom",
                ["finance", "wealth", "naval", "leverage", "investing"],
                "seed_finance_leverage",
            ),
            (
                "Financial Freedom - Passive Index Investing & DCA: Broad, low-cost index funds (The Bogleheads 3-Fund Portfolio: Total US Market + Total International + Total Bond Market) beat 90%+ of active fund managers over 15+ years. Practice Dollar-Cost Averaging (DCA) and reinvest dividends automatically to maximize compound growth without emotional market timing.",
                "financial_freedom",
                ["finance", "investing", "index_funds", "bogleheads", "dca"],
                "seed_finance_indexing",
            ),
            (
                "Financial Freedom - The Millionaire Next Door Principles: True wealth is accumulated net worth and cash-generating assets, not flashy spending. Live comfortably below your income, avoid lifestyle creep as earnings grow, maintain a 30%+ savings/investment rate, and invest the surplus into appreciating assets.",
                "financial_freedom",
                ["finance", "wealth", "savings", "frugality", "lifestyle"],
                "seed_finance_millionaire",
            ),
            (
                "Financial Freedom - Budgeting & Capital Preservation: The 50/30/20 Rule allocates 50% of take-home income to essential Needs, 30% to Wants/Lifestyle, and 20% to Investments & Debt elimination. Keep 3 to 6 months of living expenses in an Emergency Fund (high-yield savings/liquid instruments) before taking aggressive investment risks.",
                "financial_freedom",
                ["finance", "budget", "emergency_fund", "allocation", "50_30_20"],
                "seed_finance_budgeting",
            ),
            (
                "Financial Freedom - The Rule of 72 & Compound Interest: Doubling time in years = 72 divided by the expected annual rate of return. At 10% annual return, your money doubles every ~7.2 years; at 8%, every 9 years. Starting early and compounding uninterrupted is the single greatest mathematical advantage in wealth creation.",
                "financial_freedom",
                ["finance", "compound_interest", "rule_of_72", "math", "growth"],
                "seed_finance_compound",
            ),
            # 3. Developer & Engineering Mastery
            (
                "Software Engineering Standards: Python 3.10+ modern async architectures, FastMCP decorator tooling, clean exception handling, robust logging with crash reporting, and Git version control workflows.",
                "developer_knowledge",
                ["programming", "python", "fastmcp", "architecture"],
                "seed_dev_standards",
            ),
        ]
        try:
            with sqlite3.connect(str(self.db_path)) as conn:
                cursor = conn.cursor()
                for content, cat, tags, seed_key in core_seeds:
                    cursor.execute("SELECT COUNT(*) FROM memories WHERE id = ?", (seed_key,))
                    if cursor.fetchone()[0] == 0:
                        self.add_memory(
                            content=content,
                            user_id="default_user",
                            category=cat,
                            tags=tags,
                            key=seed_key,
                        )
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
        """Calculate semantic similarity using sentence embeddings (cosine similarity).

        Uses all-MiniLM-L6-v2 (22MB, CPU-optimized) from sentence-transformers for genuine
        semantic matching. "My favorite drink is coffee" will correctly score high against
        memories about "beverage preferences" \u2014 something bag-of-words Jaccard cannot do.

        Inspired by: MemGPT (UC Berkeley, 2023), Mem0 / HippoRAG (Stanford, 2024).

        Falls back to keyword-based Jaccard if sentence-transformers is not installed,
        so the system remains functional without the optional dependency.
        """
        try:
            return self._embedding_score(query, content + " " + tags_json)
        except Exception:
            pass

        # ---- Jaccard fallback (used when sentence-transformers is unavailable) ----
        def tokenize(s: str) -> set[str]:
            words = re.findall(r"\w+", s.lower())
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

        exact_boost = 0.5 if query.lower() in content.lower() else 0.0
        return min(1.0, jaccard * 1.5 + exact_boost)

    def _embedding_score(self, query: str, document: str) -> float:
        """Cosine similarity between sentence embeddings of query and document.

        Lazy-loads all-MiniLM-L6-v2 on first call. The model is cached as a class-level
        singleton to avoid reloading for every search. If the package is not installed,
        raises ImportError which is caught by _semantic_score's fallback.
        """
        import numpy as np

        model = self._get_embedding_model()
        vecs = model.encode([query, document], normalize_embeddings=True, show_progress_bar=False)
        # Cosine similarity of two unit-normalized vectors = dot product
        return float(np.dot(vecs[0], vecs[1]))

    def _text_similarity(self, text1: str, text2: str) -> float:
        """Compare similarity between two texts for deduplication."""
        words1 = set(re.findall(r"\w+", text1.lower()))
        words2 = set(re.findall(r"\w+", text2.lower()))
        if not words1 or not words2:
            return 0.0
        return len(words1.intersection(words2)) / len(words1.union(words2))
