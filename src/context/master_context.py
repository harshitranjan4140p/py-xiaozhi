"""Master System Context Provider for Ren AI.

Loads and manages the unlimited local environment context from config/master_context.md,
merging it with dynamic persistent memories and system metrics.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.logging import get_logger
from src.memory.memory_manager import MemoryManager

logger = get_logger()


class MasterContextProvider:
    """Provides structured unlimited system context to the AI."""

    _instance: MasterContextProvider | None = None

    def __init__(self, context_file: Path | str | None = None) -> None:
        if context_file:
            self.context_file = Path(context_file)
        else:
            self.context_file = Path.cwd() / "config" / "master_context.md"

    @classmethod
    def get_instance(cls) -> MasterContextProvider:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def get_master_context(self) -> str:
        """Read the full master context markdown file."""
        if not self.context_file.exists():
            return "# Master Context\n\nNo master_context.md found."
        try:
            return self.context_file.read_text(encoding="utf-8")
        except Exception as e:
            logger.error("Failed to read master context file: %s", e)
            return f"Error reading master context: {e}"

    def get_complete_runtime_context(self) -> dict[str, Any]:
        """Combine static markdown directives with live persistent memories and system context."""
        static_context = self.get_master_context()
        mem_mgr = MemoryManager.get_instance()
        live_memories = mem_mgr.list_all(limit=20)
        recent_history = mem_mgr.get_recent_history(limit=5)
        last_cmd = mem_mgr.get_last_command()

        return {
            "master_directives": static_context,
            "live_user_memories": [m.get("content") for m in live_memories],
            "last_user_command": last_cmd.get("text") if last_cmd else None,
            "recent_conversation_turns": recent_history,
        }
