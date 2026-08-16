"""Headless Cloud Sub-Agent Bridge for Deeper Reasoning Models (Ren Assistance).

Allows the fast primary voice model (Ren AI) to delegate complex, high-latency
reasoning and tool execution tasks to the secondary reasoning agent (Ren Assistance)
without blocking conversational voice interactions.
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

    @classmethod
    def get_instance(cls) -> DeepAgentWorker:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def submit_task(
        self,
        prompt: str,
        task_type: str = "deep_reasoning",
        context: str = "",
    ) -> dict[str, Any]:
        """Submit a task to be processed asynchronously by Ren Assistance."""
        task_id = uuid.uuid4().hex[:8]
        now = time.time()
        record = {
            "task_id": task_id,
            "prompt": prompt,
            "task_type": task_type,
            "context": context,
            "status": "in_progress",
            "progress_message": "Task queued and dispatched to Ren Assistance",
            "steps": ["Task initialized"],
            "created_at": now,
            "completed_at": None,
            "result": None,
            "error": None,
        }
        self._tasks[task_id] = record
        logger.info("Submitted deep reasoning task id=%s type=%s", task_id, task_type)

        # Trigger background processing
        asyncio.create_task(self._process_task(record))
        return record

    def update_progress(self, task_id: str, message: str) -> None:
        """Update live progress step for an active task."""
        if task_id in self._tasks:
            self._tasks[task_id]["progress_message"] = message
            self._tasks[task_id]["steps"].append(message)
            logger.debug("Task %s progress: %s", task_id, message)

    async def _process_task(self, record: dict[str, Any]) -> None:
        """Send task to Headless Ren Assistance client, store to Mem0, and broadcast completion."""
        task_id = record["task_id"]
        try:
            from src.mcp.headless_ren_assistance import HeadlessRenAssistanceClient

            client = HeadlessRenAssistanceClient.get_instance()
            prompt = record["prompt"]
            if record.get("context"):
                prompt = f"Context: {record['context']}\n\nTask: {prompt}"

            self.update_progress(task_id, "Ren Assistance is reasoning and executing tools...")
            result_text = await client.request_reasoning(prompt, timeout=60.0)

            record["status"] = "completed"
            record["completed_at"] = time.time()
            record["result"] = result_text
            record["progress_message"] = "Task completed successfully"

            # 1. Store full result into Mem0 shared blackboard
            try:
                MemoryManager.get_instance().remember(
                    content=f"Task Result ({record['task_type']}): {result_text}",
                    category="subagent_task_results",
                    tags=["ren_assistance", task_id, record["task_type"]],
                )
            except Exception as mem_ex:
                logger.debug("Failed to store task result to Mem0: %s", mem_ex)

            logger.info("Deep task %s completed successfully", task_id)

            # 2. Broadcast conversational re-entry cue to Ren AI
            try:
                from src.mcp.event_broadcaster import EventBroadcaster

                clean_summary = result_text[:400] if len(result_text) > 400 else result_text
                EventBroadcaster.get_instance().broadcast(
                    f"Ren Assistance completed '{record['prompt'][:60]}': {clean_summary}",
                    event_type="TASK_COMPLETED",
                )
            except Exception as ex:
                logger.debug("EventBroadcaster task broadcast error: %s", ex)

            # 3. Notify listeners
            for listener in self._listeners:
                try:
                    listener(record)
                except Exception as e:
                    logger.warning("Listener notification error: %s", e)

        except Exception as e:
            record["status"] = "failed"
            record["error"] = str(e)
            record["progress_message"] = f"Failed: {e}"
            logger.error("Deep task %s failed: %s", task_id, e)

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        return self._tasks.get(task_id)

    def list_tasks(self, limit: int = 10) -> list[dict[str, Any]]:
        return list(self._tasks.values())[-limit:]

    def add_completion_listener(
        self, listener: Callable[[dict[str, Any]], None]
    ) -> None:
        self._listeners.append(listener)
