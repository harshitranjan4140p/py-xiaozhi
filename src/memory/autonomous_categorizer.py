"""Autonomous Background Memory Consolidator for Ren AI powered by Mem0.

Monitors continuous conversation turns and autonomously extracts key user preferences,
contacts, project context, and habits, indexing them into the Mem0 Cognitive Engine.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from src.logging import get_logger
from src.memory.memory_manager import MemoryManager

logger = get_logger()


class AutonomousMemoryWorker:
    """Background worker continuously structuring conversation dialogue into Mem0 long-term memory."""

    _instance: AutonomousMemoryWorker | None = None
    _lock = threading.RLock()

    def __init__(self, memory_manager: MemoryManager | None = None) -> None:
        self.memory_manager = memory_manager or MemoryManager.get_instance()
        self._running = False
        self._processed_timestamps: set[str] = set()

    @classmethod
    def get_instance(cls) -> AutonomousMemoryWorker:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def start(self) -> None:
        """Start the background Mem0 memory consolidation loop."""
        if self._running:
            return
        self._running = True
        asyncio.create_task(self._sync_loop(), name="mem0-memory-worker")
        logger.info("Autonomous Mem0 Memory Worker started.")

    def stop(self) -> None:
        self._running = False

    async def _sync_loop(self) -> None:
        while self._running:
            try:
                self.sync_and_categorize()
            except Exception as e:
                logger.debug("Mem0 memory consolidation sync error: %s", e)
            await asyncio.sleep(10.0)

    def sync_and_categorize(self) -> int:
        """Analyze recent dialogue history and consolidate newly discovered facts via Mem0."""
        history = self.memory_manager.get_recent_history(limit=40)
        unprocessed_turns: list[dict[str, Any]] = []

        for turn in history:
            role = turn.get("role")
            ts = turn.get("timestamp", "")
            if role == "user" and ts and ts not in self._processed_timestamps:
                self._processed_timestamps.add(ts)
                unprocessed_turns.append(turn)

        if not unprocessed_turns:
            return 0

        # Feed to Mem0Engine for intelligent semantic extraction
        new_facts_count = self.memory_manager.engine.consolidate_conversation_turns(
            unprocessed_turns, user_id="default_user"
        )
        if new_facts_count > 0:
            logger.info("Mem0 successfully consolidated %d new facts from recent conversation.", new_facts_count)
        return new_facts_count
