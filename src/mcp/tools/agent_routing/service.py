"""Agent routing MCP service for hierarchical multi-model delegation."""

from __future__ import annotations

import json
from typing import Any

from src.mcp.deep_agent_worker import DeepAgentWorker


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class AgentRoutingService:
    """Service to delegate deep tasks to the secondary reasoning agent."""

    def __init__(self, worker: DeepAgentWorker | None = None) -> None:
        self.worker = worker or DeepAgentWorker.get_instance()

    def delegate_deep_task_payload(self, args: dict[str, Any]) -> str:
        prompt = (args.get("prompt") or "").strip()
        if not prompt:
            raise ValueError("prompt is required to delegate a deep task")
        task_type = (args.get("task_type") or "deep_reasoning").strip()
        context = (args.get("context") or "").strip()

        record = self.worker.submit_task(
            prompt=prompt, task_type=task_type, context=context
        )
        return _json(
            {
                "status": "delegated",
                "task_id": record["task_id"],
                "task_type": record["task_type"],
                "message": (
                    f"Task has been assigned to the secondary reasoning agent ({task_type}). "
                    "You can inform the user that the deep analysis is underway in the background."
                ),
            }
        )

    def get_task_status_payload(self, args: dict[str, Any]) -> str:
        task_id = (args.get("task_id") or "").strip()
        if not task_id:
            raise ValueError("task_id is required")

        task = self.worker.get_task(task_id)
        if not task:
            return _json({"status": "not_found", "task_id": task_id})
        return _json({"status": "found", "task": task})

    def list_recent_tasks_payload(
        self, args: dict[str, Any] | None = None
    ) -> str:
        limit = max(1, min(int((args or {}).get("limit", 10)), 20))
        tasks = self.worker.list_tasks(limit=limit)
        return _json({"total": len(tasks), "tasks": tasks})
