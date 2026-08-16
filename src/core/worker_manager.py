"""Worker Task Manager for Conductor-Worker Architecture (Option C).

Coordinates local asynchronous background sub-agent workers, tracks task lifecycle,
emits live HUD UI activity events, and persists task results into unified Mem0 memory.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

from src.core.event_bus import EventBus, Events
from src.logging import get_logger
from src.memory.memory_manager import MemoryManager

logger = get_logger()


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class BackgroundTask:
    task_id: str
    task_type: str
    prompt: str
    status: TaskStatus = TaskStatus.PENDING
    steps: list[str] = field(default_factory=list)
    result: str | None = None
    error: str | None = None
    created_at: float = field(default_factory=time.time)
    completed_at: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "prompt": self.prompt,
            "status": self.status.value,
            "steps": self.steps,
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "completed_at": self.completed_at,
            "duration_seconds": round((self.completed_at or time.time()) - self.created_at, 2),
        }


class WorkerTaskManager:
    """Singleton manager for dispatching and tracking asynchronous local worker tasks."""

    _instance: WorkerTaskManager | None = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._tasks: dict[str, BackgroundTask] = {}
        self._async_tasks: dict[str, asyncio.Task] = {}
        self._event_bus: EventBus | None = None
        self._mem_manager = MemoryManager.get_instance()

    @classmethod
    def get_instance(cls) -> WorkerTaskManager:
        with cls._lock:
            if cls._instance is None:
                cls._instance = WorkerTaskManager()
            return cls._instance

    def set_event_bus(self, event_bus: EventBus) -> None:
        self._event_bus = event_bus

    def spawn_task(
        self,
        prompt: str,
        task_type: str = "general",
        context: str = "",
    ) -> BackgroundTask:
        """Spawn an asynchronous background task without blocking the caller."""
        task_id = f"task_{uuid.uuid4().hex[:8]}"
        bg_task = BackgroundTask(task_id=task_id, task_type=task_type, prompt=prompt)

        with self._lock:
            self._tasks[task_id] = bg_task

        # Launch async execution
        try:
            loop = asyncio.get_running_loop()
            async_task = loop.create_task(self._run_task_coroutine(bg_task, context))
            self._async_tasks[task_id] = async_task
        except RuntimeError:
            # If no running loop in thread, spawn in new thread
            threading.Thread(
                target=lambda: asyncio.run(self._run_task_coroutine(bg_task, context)),
                daemon=True,
            ).start()

        self._emit_activity(bg_task, f"Task spawned: {prompt}")
        logger.info("Spawned background worker task [%s] (%s): %s", task_id, task_type, prompt)
        return bg_task

    async def _run_task_coroutine(self, bg_task: BackgroundTask, context: str) -> None:
        """Execute task asynchronously via AutonomousTaskRunner."""
        bg_task.status = TaskStatus.RUNNING
        self._emit_activity(bg_task, "Worker started task execution...")

        def _on_step(step_msg: str) -> None:
            bg_task.steps.append(step_msg)
            self._emit_activity(bg_task, step_msg)

        try:
            from src.mcp.autonomous_task_runner import AutonomousTaskRunner
            runner = AutonomousTaskRunner()
            result = await runner.execute_task(
                prompt=bg_task.prompt,
                task_type=bg_task.task_type,
                context=context,
                on_progress=_on_step,
            )
            bg_task.status = TaskStatus.COMPLETED
            bg_task.result = result
            bg_task.completed_at = time.time()
            self._emit_activity(bg_task, f"Completed: {result}")

            # Index result in Mem0 for shared memory recall across Conductor and Workers
            try:
                self._mem_manager.save(
                    f"Subagent Worker Task ({bg_task.task_type}): '{bg_task.prompt}' -> Result: {result}",
                    category="subagent_task_results",
                )
            except Exception as mem_err:
                logger.debug("Mem0 task result save notice: %s", mem_err)

            logger.info("Background worker task [%s] completed successfully: %s", bg_task.task_id, result)
        except asyncio.CancelledError:
            bg_task.status = TaskStatus.CANCELLED
            bg_task.error = "Task cancelled by user"
            bg_task.completed_at = time.time()
            self._emit_activity(bg_task, "Task cancelled")
            logger.info("Background worker task [%s] was cancelled", bg_task.task_id)
        except Exception as e:
            bg_task.status = TaskStatus.FAILED
            bg_task.error = str(e)
            bg_task.completed_at = time.time()
            self._emit_activity(bg_task, f"Error: {e}")
            logger.error("Background worker task [%s] failed: %s", bg_task.task_id, e, exc_info=True)

    def _emit_activity(self, bg_task: BackgroundTask, detail: str) -> None:
        """Emit live SUBAGENT_ACTIVITY event for HUD visual display."""
        if not self._event_bus:
            return
        payload = {
            "type": "subagent_activity",
            "task_id": bg_task.task_id,
            "task_type": bg_task.task_type,
            "status": bg_task.status.value,
            "prompt": bg_task.prompt,
            "detail": detail,
            "timestamp": time.time(),
        }
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._event_bus.emit(Events.SUBAGENT_ACTIVITY, payload))
        except RuntimeError:
            pass

    def get_task(self, task_id: str) -> BackgroundTask | None:
        with self._lock:
            return self._tasks.get(task_id)

    def list_tasks(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            all_tasks = sorted(self._tasks.values(), key=lambda t: t.created_at, reverse=True)
            return [t.to_dict() for t in all_tasks[:limit]]

    def cancel_task(self, task_id: str) -> bool:
        with self._lock:
            async_task = self._async_tasks.get(task_id)
            if async_task and not async_task.done():
                async_task.cancel()
                return True
        return False
