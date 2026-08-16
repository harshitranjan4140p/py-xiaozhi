"""Mem0 Memory service for personalized, self-updating agent memory."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from src.logging import get_logger
from src.memory.memory_manager import MemoryManager

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class Mem0MemoryService:
    """Intelligent memory layer organizing user preferences, facts, and conversation context."""

    def __init__(self) -> None:
        self.mem_manager = MemoryManager.get_instance()
        self._mem0_instance = None
        self._init_mem0()

    def _init_mem0(self) -> None:
        try:
            from mem0 import Memory

            self._mem0_instance = Memory()
            logger.info("Native Mem0 memory backend initialized successfully")
        except Exception as e:
            logger.info("Mem0 library notice: %s; using local persistent memory backend", e)
            self._mem0_instance = None

    async def add_memory_payload(self, args: dict[str, Any]) -> str:
        """Add a memory, fact, preference, or conversational snippet."""
        content = (args.get("content") or args.get("text") or "").strip()
        if not content:
            raise ValueError("content is required")
        user_id = str(args.get("user_id", "default_user"))

        if self._mem0_instance:
            try:
                loop = asyncio.get_running_loop()
                res = await loop.run_in_executor(
                    None, lambda: self._mem0_instance.add(content, user_id=user_id)
                )
                return _json({"status": "success", "backend": "mem0", "result": res})
            except Exception as e:
                logger.warning("Mem0 native add failed: %s; falling back to local memory", e)

        # Local Persistent Memory Backend
        saved = self.mem_manager.remember(
            content=content,
            category="mem0_extracted",
            tags=[user_id, "mem0"],
        )
        return _json(
            {
                "status": "success",
                "backend": "local_persistent_memory",
                "memory_id": saved.get("id"),
                "content": content,
                "message": "Memory indexed and persisted permanently.",
            }
        )

    async def search_memories_payload(self, args: dict[str, Any]) -> str:
        """Search relevant user memories using semantic query matching."""
        query = (args.get("query") or "").strip()
        if not query:
            raise ValueError("query is required")
        limit = max(1, min(int(args.get("limit", 5)), 20))
        user_id = str(args.get("user_id", "default_user"))

        if self._mem0_instance:
            try:
                loop = asyncio.get_running_loop()
                res = await loop.run_in_executor(
                    None, lambda: self._mem0_instance.search(query, user_id=user_id, limit=limit)
                )
                return _json({"status": "success", "backend": "mem0", "results": res})
            except Exception as e:
                logger.warning("Mem0 search error: %s; using local search", e)

        # Local search
        results = self.mem_manager.recall(query=query, limit=limit)
        return _json(
            {
                "status": "success",
                "backend": "local_persistent_memory",
                "query": query,
                "total_found": len(results),
                "memories": results,
            }
        )

    async def get_all_memories_payload(self, args: dict[str, Any] | None = None) -> str:
        """Retrieve all long-term memories and user facts."""
        args = args or {}
        limit = max(1, min(int(args.get("limit", 20)), 100))
        user_id = str(args.get("user_id", "default_user"))

        if self._mem0_instance:
            try:
                loop = asyncio.get_running_loop()
                res = await loop.run_in_executor(
                    None, lambda: self._mem0_instance.get_all(user_id=user_id)
                )
                return _json({"status": "success", "backend": "mem0", "memories": res})
            except Exception:
                pass

        all_mems = self.mem_manager.list_all(limit=limit)
        return _json(
            {
                "status": "success",
                "backend": "local_persistent_memory",
                "total": len(all_mems),
                "memories": all_mems,
            }
        )
