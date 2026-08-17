"""Persistent Memory Store for Ren AI backed by the Mem0 Cognitive Engine.

Provides unified thread-safe memory management, continuous dialogue turn history,
and semantic fact recall across sessions and PC restarts.
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.logging import get_logger
from src.memory.mem0_engine import Mem0Engine

logger = get_logger()


class MemoryManager:
    """Thread-safe persistent memory and conversation history manager powered by Mem0."""

    _instance: MemoryManager | None = None
    _lock = threading.RLock()

    def __init__(self, storage_path: Path | str | None = None) -> None:
        if storage_path:
            self._storage_path = Path(storage_path)
            self._history_path = self._storage_path.parent / "conversation_history.json"
            engine_dir = self._storage_path.parent / "mem0_store"
        else:
            runtime_dir = Path.cwd() / ".runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            self._storage_path = runtime_dir / "persistent_memory.json"
            self._history_path = runtime_dir / "conversation_history.json"
            engine_dir = runtime_dir / "mem0_store"

        self.engine = Mem0Engine(storage_dir=engine_dir)
        self._history: list[dict[str, Any]] = []
        self._load_history()

    @classmethod
    def get_instance(cls) -> MemoryManager:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _load_history(self) -> None:
        with self._lock:
            if self._history_path.exists():
                try:
                    hist = json.loads(self._history_path.read_text(encoding="utf-8"))
                    if isinstance(hist, list):
                        self._history = hist
                    else:
                        self._history = []
                except Exception as e:
                    logger.error("Failed to load conversation history file: %s", e)
                    self._history = []
            else:
                self._history = []

    def _save_history(self) -> None:
        with self._lock:
            try:
                self._history_path.parent.mkdir(parents=True, exist_ok=True)
                # Keep last 500 dialogue turns on disk
                trimmed = self._history[-500:]
                temp_path = self._history_path.with_suffix(".tmp")
                temp_path.write_text(
                    json.dumps(trimmed, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                temp_path.replace(self._history_path)
            except Exception as e:
                logger.error("Failed to write conversation history file: %s", e)

    # -----------------------------------------------------------------------
    # Continuous Conversation Dialogue History
    # -----------------------------------------------------------------------
    def log_turn(
        self,
        role: str,
        text: str,
        *,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        """Automatically log every user command and assistant response."""
        text_clean = str(text or "").strip()
        if not text_clean:
            return

        with self._lock:
            now_iso = datetime.now(timezone.utc).isoformat()
            entry = {
                "role": role,  # 'user' or 'assistant'
                "text": text_clean,
                "timestamp": now_iso,
            }
            if metadata:
                entry["metadata"] = metadata
            self._history.append(entry)
            self._save_history()
            logger.debug("Logged conversation turn: %s: %s", role, text_clean[:60])

        try:
            from src.memory.gin_continuity import GinContinuityEngine
            engine = GinContinuityEngine.get_instance()
            if role == "user":
                engine.evidence_journal.record_turn_start(
                    turn_id=f"turn_{int(time.time()*1000)}",
                    session_id="default_session",
                    user_input=text_clean,
                )
        except Exception as e:
            logger.debug("GinContinuityEngine journal bridge: %s", e)

    def get_recent_history(self, limit: int = 10) -> list[dict[str, Any]]:
        """Retrieve recent dialogue history across all sessions."""
        with self._lock:
            return self._history[-limit:]

    def get_last_command(self) -> dict[str, Any] | None:
        """Get the most recent command / prompt from the user."""
        with self._lock:
            for entry in reversed(self._history):
                if entry.get("role") == "user":
                    return entry
            return None

    # -----------------------------------------------------------------------
    # Mem0 Semantic Memory Interface
    # -----------------------------------------------------------------------
    def remember(
        self,
        content: str,
        category: str = "general",
        tags: list[str] | None = None,
        key: str | None = None,
        user_id: str = "default_user",
    ) -> dict[str, Any]:
        """Store a fact or preference in persistent memory using Mem0."""
        try:
            from src.memory.gin_continuity import GinContinuityEngine
            GinContinuityEngine.get_instance().register_user_fact(content)
        except Exception:
            pass

        return self.engine.add_memory(
            content=content,
            user_id=user_id,
            category=category,
            tags=tags,
            key=key,
        )

    def save(
        self,
        content: str,
        category: str = "general",
        tags: list[str] | None = None,
        key: str | None = None,
        user_id: str = "default_user",
    ) -> dict[str, Any]:
        """Alias for remember."""
        return self.remember(content=content, category=category, tags=tags, key=key, user_id=user_id)

    def recall(
        self,
        query: str = "",
        category: str = "",
        limit: int = 15,
        user_id: str = "default_user",
    ) -> list[dict[str, Any]]:
        """Retrieve memories matching a query, category, or tag using Mem0 semantic search."""
        return self.engine.search(
            query=query,
            user_id=user_id,
            category=category,
            limit=limit,
        )

    def forget(self, memory_id_or_query: str, user_id: str = "default_user") -> bool:
        """Delete a memory by its ID or content match."""
        return self.engine.delete(memory_id_or_query, user_id=user_id)

    def list_all(self, limit: int = 50, user_id: str = "default_user") -> list[dict[str, Any]]:
        """List all stored memories in order of recency."""
        return self.engine.get_all(user_id=user_id, limit=limit)

    def get_context_summary(self, query: str = "") -> dict[str, Any]:
        """Get structured summary of recent conversation + semantically matched preferences."""
        with self._lock:
            recent_turns = self._history[-6:]
            memories = self.recall(query=query, limit=8) if query else self.list_all(limit=8)
            last_user_cmd = self.get_last_command()
            return {
                "last_user_command": (
                    last_user_cmd.get("text") if last_user_cmd else None
                ),
                "last_interaction_time": (
                    last_user_cmd.get("timestamp") if last_user_cmd else None
                ),
                "recent_dialogue_turns": recent_turns,
                "stored_facts_and_preferences": [
                    m.get("content") for m in memories
                ],
            }
