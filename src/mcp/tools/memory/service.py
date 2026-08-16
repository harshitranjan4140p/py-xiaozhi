"""Persistent Memory MCP Service."""

from __future__ import annotations

import json
from typing import Any

from src.memory.memory_manager import MemoryManager


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class MemoryToolService:
    """MCP interface to query and update long-term persistent memory."""

    def __init__(self, manager: MemoryManager | None = None) -> None:
        self.manager = manager or MemoryManager.get_instance()

    def save_memory_payload(self, args: dict[str, Any]) -> str:
        content = (args.get("content") or "").strip()
        if not content:
            raise ValueError("content is required to save a memory")
        category = (args.get("category") or "general").strip()
        tags = args.get("tags") or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        key = (args.get("key") or "").strip() or None

        entry = self.manager.remember(
            content=content, category=category, tags=tags, key=key
        )
        return _json(
            {
                "status": "saved",
                "memory_id": entry["id"],
                "content": entry["content"],
                "category": entry["category"],
            }
        )

    def recall_memory_payload(self, args: dict[str, Any]) -> str:
        query = (args.get("query") or "").strip()
        category = (args.get("category") or "").strip()
        limit = max(1, min(int(args.get("limit", 10)), 30))

        memories = self.manager.recall(
            query=query, category=category, limit=limit
        )
        return _json(
            {
                "query": query,
                "category": category,
                "found_count": len(memories),
                "memories": memories,
            }
        )

    def forget_memory_payload(self, args: dict[str, Any]) -> str:
        target = (args.get("memory_id_or_content") or "").strip()
        if not target:
            raise ValueError("memory_id_or_content is required to forget memory")

        success = self.manager.forget(target)
        return _json(
            {
                "status": "forgotten" if success else "not_found",
                "target": target,
            }
        )

    def list_all_payload(self, args: dict[str, Any] | None = None) -> str:
        limit = max(1, min(int((args or {}).get("limit", 30)), 50))
        memories = self.manager.list_all(limit=limit)
        return _json({"total": len(memories), "memories": memories})

    def get_recent_history_payload(
        self, args: dict[str, Any] | None = None
    ) -> str:
        limit = max(1, min(int((args or {}).get("limit", 10)), 30))
        history = self.manager.get_recent_history(limit=limit)
        return _json({"total_turns": len(history), "history": history})

    def get_last_command_payload(
        self, _args: dict[str, Any] | None = None
    ) -> str:
        last_cmd = self.manager.get_last_command()
        if not last_cmd:
            return _json(
                {
                    "status": "not_found",
                    "message": "No previous user command recorded in history yet.",
                }
            )
        return _json({"status": "found", "last_command": last_cmd})

    def get_context_payload(
        self, _args: dict[str, Any] | None = None
    ) -> str:
        summary = self.manager.get_context_summary()
        return _json({"status": "success", "context": summary})

    def save_contact_payload(self, args: dict[str, Any]) -> str:
        name = (args.get("name") or "").strip()
        phone = (args.get("phone") or "").strip()
        relationship = (args.get("relationship") or "").strip()

        if not name or not phone:
            raise ValueError("name and phone are required to save a contact")

        content = f"Contact {name}: {phone}"
        if relationship:
            content += f" ({relationship})"

        entry = self.manager.remember(
            content=content,
            category="contacts",
            tags=["contacts", name.lower()],
            key=f"contact_{name.lower()}",
        )
        return _json(
            {
                "status": "saved",
                "name": name,
                "phone": phone,
                "entry_id": entry["id"],
            }
        )

    def get_contact_payload(self, args: dict[str, Any]) -> str:
        name = (args.get("name") or "").strip()
        if not name:
            contacts = self.manager.recall(category="contacts", limit=20)
            return _json({"status": "all_contacts", "contacts": contacts})

        memories = self.manager.recall(query=name, category="contacts", limit=5)
        phone = None
        for m in memories:
            digits = "".join(c for c in m.get("content", "") if c.isdigit())
            if len(digits) >= 10:
                phone = digits
                break

        return _json(
            {
                "status": "found" if memories else "not_found",
                "name": name,
                "phone": phone,
                "matches": memories,
            }
        )


