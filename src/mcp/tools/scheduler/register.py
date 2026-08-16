"""FastMCP Tool Registration for Scheduler and Reminder Services."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from src.core.scheduler import Scheduler
from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class SchedulerService:
    """Service handling FastMCP scheduler commands."""

    def __init__(self) -> None:
        self.scheduler = Scheduler.get_instance()

    def set_reminder_payload(self, args: dict[str, Any]) -> str:
        """Schedule a new reminder in natural language (e.g. '10 minutes', '1 hour', '30s')."""
        message = str(args.get("message") or "").strip()
        time_spec = str(args.get("time") or args.get("delay") or args.get("duration") or "60s").strip()

        if not message:
            return _json({"status": "error", "message": "Reminder message is required"})

        entry = self.scheduler.add_reminder(message=message, time_spec=time_spec)
        delay_sec = round(entry["trigger_at"] - time.time(), 1)
        return _json({
            "status": "success",
            "action": "reminder_scheduled",
            "id": entry["id"],
            "message": message,
            "trigger_in_seconds": delay_sec,
            "due_time": entry["due_iso"],
            "note": f"Reminder set for '{message}' in {time_spec}.",
        })

    def list_reminders_payload(self, _args: dict[str, Any] | None = None) -> str:
        """List all upcoming active reminders with countdowns."""
        reminders = self.scheduler.list_active()
        now = time.time()
        results = []
        for r in reminders:
            remaining = max(0.0, round(r.get("trigger_at", 0) - now, 1))
            results.append({
                "id": r.get("id"),
                "message": r.get("message"),
                "remaining_seconds": remaining,
                "due_time": r.get("due_iso"),
            })
        return _json({
            "status": "success",
            "count": len(results),
            "reminders": results,
        })

    def cancel_reminder_payload(self, args: dict[str, Any]) -> str:
        """Cancel an active scheduled reminder."""
        reminder_id = str(args.get("reminder_id") or args.get("id") or "").strip()
        if not reminder_id:
            return _json({"status": "error", "message": "reminder_id is required"})

        success = self.scheduler.cancel(reminder_id)
        if success:
            return _json({"status": "success", "message": f"Reminder {reminder_id} cancelled."})
        return _json({"status": "not_found", "message": f"Active reminder with id '{reminder_id}' not found."})


def register_scheduler_tools(
    add_tool: Callable[[McpTool], None], service: SchedulerService | None = None
) -> None:
    svc = service or SchedulerService()

    tools = [
        McpTool(
            "self.schedule.set_reminder",
            "Set a real-time reminder or alarm with natural time delay (e.g. '10 minutes', '30 seconds', '2 hours', '10m').",
            PropertyList(
                [
                    Property("message", PropertyType.STRING),
                    Property("time", PropertyType.STRING, default_value="60s"),
                ]
            ),
            svc.set_reminder_payload,
        ),
        McpTool(
            "self.schedule.list_reminders",
            "List all upcoming active reminders and alarms.",
            PropertyList([]),
            svc.list_reminders_payload,
        ),
        McpTool(
            "self.schedule.cancel_reminder",
            "Cancel an upcoming scheduled reminder by its ID.",
            PropertyList(
                [
                    Property("reminder_id", PropertyType.STRING),
                ]
            ),
            svc.cancel_reminder_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered 3 Scheduler FastMCP tools")
