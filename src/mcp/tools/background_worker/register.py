"""Register FastMCP Background Worker Tools for Conductor-Worker Architecture."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from src.core.worker_manager import WorkerTaskManager
from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def register_background_worker_tools(
    add_tool: Callable[[McpTool], None], manager: WorkerTaskManager | None = None
) -> None:
    mgr = manager or WorkerTaskManager.get_instance()

    def run_task_payload(args: dict[str, Any]) -> str:
        prompt = str(args.get("task_description") or args.get("prompt") or "").strip()
        task_type = str(args.get("task_type") or "general").strip().lower()
        context = str(args.get("context") or "").strip()

        if not prompt:
            return _json({"status": "error", "message": "task_description is required"})

        task = mgr.spawn_task(prompt=prompt, task_type=task_type, context=context)
        return _json({
            "status": "spawned",
            "task_id": task.task_id,
            "task_type": task.task_type,
            "message": f"Task '{prompt}' dispatched to background worker. I will execute this asynchronously while you continue chatting!",
            "instructions_for_ren": "Verbally acknowledge Harshit immediately that you are doing this in the background, and ask what else he needs.",
        })

    def get_status_payload(args: dict[str, Any]) -> str:
        task_id = str(args.get("task_id") or "").strip()
        if not task_id:
            return _json({"status": "error", "message": "task_id is required"})
        task = mgr.get_task(task_id)
        if not task:
            return _json({"status": "not_found", "message": f"Task {task_id} not found"})
        return _json(task.to_dict())

    def list_tasks_payload(args: dict[str, Any] | None = None) -> str:
        limit = int((args or {}).get("limit", 10))
        tasks = mgr.list_tasks(limit=limit)
        return _json({"status": "success", "count": len(tasks), "tasks": tasks})

    def cancel_task_payload(args: dict[str, Any]) -> str:
        task_id = str(args.get("task_id") or "").strip()
        if not task_id:
            return _json({"status": "error", "message": "task_id is required"})
        cancelled = mgr.cancel_task(task_id)
        return _json({"status": "success" if cancelled else "not_running", "task_id": task_id, "cancelled": cancelled})

    tools = [
        McpTool(
            "self.worker.run_task",
            (
                "Dispatch a heavy or multi-step task (deep web research, WhatsApp dispatch with screenshot/files, "
                "computer use, or file compilation) to the local asynchronous background worker. "
                "Returns immediately so the voice conversation continues without any lag or freezing."
            ),
            PropertyList(
                [
                    Property("task_description", PropertyType.STRING),
                    Property("task_type", PropertyType.STRING, default_value="general"),
                    Property("context", PropertyType.STRING, default_value=""),
                ]
            ),
            run_task_payload,
        ),
        McpTool(
            "self.worker.get_task_status",
            "Check the live execution status, step logs, or final outcome of a background worker task.",
            PropertyList(
                [
                    Property("task_id", PropertyType.STRING),
                ]
            ),
            get_status_payload,
        ),
        McpTool(
            "self.worker.list_active_tasks",
            "List recent and active background worker tasks with their execution statuses.",
            PropertyList(
                [
                    Property("limit", PropertyType.INTEGER, default_value=10, min_value=1, max_value=50),
                ]
            ),
            list_tasks_payload,
        ),
        McpTool(
            "self.worker.cancel_task",
            "Cancel a currently running background worker task by task ID.",
            PropertyList(
                [
                    Property("task_id", PropertyType.STRING),
                ]
            ),
            cancel_task_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d FastMCP Background Worker tools", len(tools))
