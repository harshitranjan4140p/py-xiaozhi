"""Session Audit & Diagnostic Tracer for Ren AI.

Maintains a comprehensive, human-readable and structured log of all conversational
interactions, user speech inputs (STT), MCP tool invocations, tool outputs,
sub-agent delegations, and assistant replies (TTS) in .runtime/session_audit.log.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.logging import get_logger

logger = get_logger()


class SessionTracer:
    """Thread-safe diagnostic tracer for session lifecycle and tool interactions."""

    _instance: SessionTracer | None = None
    _lock = threading.RLock()

    def __init__(self, log_dir: Path | str | None = None) -> None:
        if log_dir:
            self.runtime_dir = Path(log_dir)
        else:
            self.runtime_dir = Path.cwd() / ".runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)

        self.text_log_path = self.runtime_dir / "session_audit.log"
        self.jsonl_log_path = self.runtime_dir / "session_audit.jsonl"
        self._step_counter = 0

    @classmethod
    def get_instance(cls) -> SessionTracer:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _append(self, event_type: str, details: dict[str, Any], summary_line: str) -> None:
        with self._lock:
            self._step_counter += 1
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            record = {
                "step": self._step_counter,
                "timestamp": now_iso,
                "type": event_type,
                "details": details,
            }

            # 1. Append structured JSONL
            try:
                with open(self.jsonl_log_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
            except Exception as e:
                logger.error("Failed to write jsonl audit log: %s", e)

            # 2. Append readable text log
            try:
                with open(self.text_log_path, "a", encoding="utf-8") as f:
                    f.write(f"[{now_iso}] [STEP {self._step_counter:04d}] [{event_type.upper()}] {summary_line}\n")
                    if details:
                        detail_str = json.dumps(details, ensure_ascii=False, indent=2)
                        for line in detail_str.splitlines():
                            f.write(f"    {line}\n")
                    f.write("-" * 75 + "\n")
            except Exception as e:
                logger.error("Failed to write text audit log: %s", e)

    def log_user_speech(self, text: str, *, session_id: str = "") -> None:
        """Log incoming user voice/STT input."""
        self._append(
            "USER_SPEECH",
            {"text": text, "session_id": session_id},
            f'User said: "{text}"',
        )

    def log_assistant_speech(self, text: str, *, session_id: str = "") -> None:
        """Log assistant voice/TTS output."""
        self._append(
            "ASSISTANT_REPLY",
            {"text": text, "session_id": session_id},
            f'Assistant replied: "{text}"',
        )

    def log_tool_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        request_id: int | str = 0,
    ) -> None:
        """Log an incoming MCP tool invocation."""
        self._append(
            "TOOL_CALL",
            {"request_id": request_id, "tool_name": tool_name, "arguments": arguments},
            f"Executing tool '{tool_name}' with args: {arguments}",
        )

    def log_tool_result(
        self,
        tool_name: str,
        result: Any,
        request_id: int | str = 0,
        error: str | None = None,
    ) -> None:
        """Log the result or error of an MCP tool execution."""
        status = "ERROR" if error else "SUCCESS"
        self._append(
            f"TOOL_{status}",
            {
                "request_id": request_id,
                "tool_name": tool_name,
                "result": result,
                "error": error,
            },
            f"Tool '{tool_name}' finished [{status}]",
        )

    def log_delegated_task(self, task_id: str, prompt: str, agent_target: str = "Ren Assistance") -> None:
        """Log when a task is delegated to the secondary cloud agent."""
        self._append(
            "DELEGATED_TASK",
            {"task_id": task_id, "target": agent_target, "prompt": prompt},
            f"Delegated to '{agent_target}' (Task ID: {task_id}): {prompt[:80]}",
        )

    def log_memory_event(self, action: str, content: str, category: str = "") -> None:
        """Log memory operations (save, recall, forget)."""
        self._append(
            f"MEMORY_{action.upper()}",
            {"content": content, "category": category},
            f"Memory {action}: category='{category}' -> {content[:80]}",
        )

    def get_recent_trace(self, lines: int = 50) -> str:
        """Read recent lines of the readable audit log."""
        if not self.text_log_path.exists():
            return "No audit logs recorded yet."
        try:
            content = self.text_log_path.read_text(encoding="utf-8")
            all_lines = content.splitlines()
            return "\n".join(all_lines[-lines:])
        except Exception as e:
            return f"Error reading audit log: {e}"
