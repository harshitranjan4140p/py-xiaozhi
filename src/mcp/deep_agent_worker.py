"""Headless Sub-Agent Bridge & Autonomous Task Worker for Ren AI.

Allows the fast primary voice model (Ren AI) to delegate complex, compound reasoning
and tool execution tasks to the autonomous background worker without blocking conversational voice interactions.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any, Callable

from src.logging import get_logger
from src.memory.memory_manager import MemoryManager

logger = get_logger()


class DeepAgentWorker:
    """Manages asynchronous task delegation, live progress, and shared memory consolidation."""

    _instance: DeepAgentWorker | None = None

    def __init__(self) -> None:
        self._tasks: dict[str, dict[str, Any]] = {}
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._event_bus = None

    @classmethod
    def get_instance(cls) -> DeepAgentWorker:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def set_event_bus(self, event_bus: Any) -> None:
        """Inject EventBus for live GUI/QML activity broadcasting."""
        self._event_bus = event_bus

    def clear_tasks(self) -> None:
        """Clear all tasks (useful for test resets)."""
        self._tasks.clear()

    def has_active_tasks(self) -> bool:
        """Check if any task created in the last 120 seconds is actively running."""
        now = time.time()
        return any(
            t.get("status") == "in_progress" and (now - t.get("created_at", 0)) < 120
            for t in self._tasks.values()
        )

    def _evict_old_tasks(self, max_completed_age_seconds: float = 3600.0) -> None:
        """Evict completed/failed tasks older than max_completed_age_seconds (default: 1 hour).

        Prevents the _tasks dict from growing unboundedly over long sessions.
        Inspired by AutoGen v0.4's explicit task lifecycle management.
        """
        cutoff = time.time() - max_completed_age_seconds
        stale_keys = [
            k for k, v in self._tasks.items()
            if v.get("status") in ("completed", "failed")
            and v.get("completed_at") is not None
            and v["completed_at"] < cutoff
        ]
        for k in stale_keys:
            del self._tasks[k]
        if stale_keys:
            logger.debug("DeepAgentWorker: evicted %d stale tasks", len(stale_keys))

    def submit_task(
        self,
        prompt: str,
        task_type: str = "deep_reasoning",
        context: str = "",
    ) -> dict[str, Any]:
        """Submit a task to be processed asynchronously."""
        # Evict stale completed/failed tasks before adding new ones (prevents memory leak)
        self._evict_old_tasks()

        task_id = uuid.uuid4().hex[:8]
        now = time.time()
        record = {
            "task_id": task_id,
            "prompt": prompt,
            "task_type": task_type,
            "context": context,
            "status": "in_progress",
            "progress_message": "Task queued and started",
            "steps": ["Task initialized"],
            "created_at": now,
            "completed_at": None,
            "result": None,
            "error": None,
        }
        self._tasks[task_id] = record
        logger.info("Submitted deep task id=%s type=%s: %s", task_id, task_type, prompt)

        self._emit_activity("WORKING", task_id, prompt, "Task initialized")

        # Trigger background execution with a named task for debuggability
        asyncio.create_task(self._process_task(record), name=f"deep_agent_{task_id}")
        return record

    def update_progress(self, task_id: str, message: str) -> None:
        """Update live progress step for an active task."""
        if task_id in self._tasks:
            self._tasks[task_id]["progress_message"] = message
            self._tasks[task_id]["steps"].append(message)
            logger.info("Task %s progress: %s", task_id, message)
            prompt = self._tasks[task_id].get("prompt", "")
            self._emit_activity("WORKING", task_id, prompt, message)

    def _emit_activity(self, state: str, task_id: str, prompt: str, step: str, result: str = "") -> None:
        """Notify listeners and EventBus for live GUI/HUD visualization."""
        payload = {
            "state": state,
            "task_id": task_id,
            "prompt": prompt,
            "step": step,
            "result": result,
            "timestamp": time.time(),
        }
        if self._event_bus:
            try:
                from src.core.event_bus import Events
                res = self._event_bus.emit(Events.SUBAGENT_ACTIVITY, payload)
                if asyncio.iscoroutine(res):
                    try:
                        loop = asyncio.get_running_loop()
                        loop.create_task(res)
                    except RuntimeError:
                        pass
            except Exception as e:
                logger.debug("EventBus SUBAGENT_ACTIVITY emit error: %s", e)

        for listener in self._listeners:
            try:
                listener(payload)
            except Exception as e:
                logger.debug("Listener notify error: %s", e)

    async def _process_task(self, record: dict[str, Any]) -> None:
        """Execute task autonomously, store to Mem0, and broadcast completion."""
        task_id = record["task_id"]
        prompt = record["prompt"]
        task_type = record.get("task_type", "general")
        context = record.get("context", "")

        try:
            from src.mcp.autonomous_task_runner import AutonomousTaskRunner

            runner = AutonomousTaskRunner()
            result_text = await runner.execute_task(
                prompt=prompt,
                task_type=task_type,
                context=context,
                on_progress=lambda msg: self.update_progress(task_id, msg),
            )

            record["status"] = "completed"
            record["completed_at"] = time.time()
            record["result"] = result_text
            record["progress_message"] = "Task completed successfully"

            self._emit_activity("IDLE", task_id, prompt, "Completed", result=result_text)

            # 1. Store full result into Mem0 shared blackboard
            try:
                MemoryManager.get_instance().remember(
                    content=f"Task Result ({task_type}): {result_text}",
                    category="subagent_task_results",
                    tags=["ren_assistance", task_id, task_type],
                )
            except Exception as mem_ex:
                logger.debug("Failed to store task result to Mem0: %s", mem_ex)

            logger.info("Deep task %s completed successfully: %s", task_id, result_text[:100])

            # 2. Broadcast conversational re-entry cue to Ren AI
            try:
                from src.mcp.event_broadcaster import EventBroadcaster

                clean_summary = result_text[:400] if len(result_text) > 400 else result_text
                EventBroadcaster.get_instance().broadcast(
                    f"Ren completed '{record['prompt'][:60]}': {clean_summary}",
                    event_type="TASK_COMPLETED",
                )
            except Exception as ex:
                logger.debug("EventBroadcaster task broadcast error: %s", ex)

        except Exception as e:
            record["status"] = "failed"
            record["error"] = str(e)
            record["progress_message"] = f"Failed: {e}"
            self._emit_activity("ERROR", task_id, prompt, f"Failed: {e}")
            logger.error("Deep task %s failed: %s", task_id, e)

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        return self._tasks.get(task_id)

    def list_tasks(self, limit: int = 10) -> list[dict[str, Any]]:
        return list(self._tasks.values())[-limit:]

    def add_completion_listener(
        self, listener: Callable[[dict[str, Any]], None]
    ) -> None:
        self._listeners.append(listener)
