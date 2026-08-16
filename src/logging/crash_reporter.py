"""Crash Reporting & Persistent Session Diagnostics for Ren AI.

Maintains automatic crash reports, unhandled exception captures, and per-run session logs
so that issues from previous runs can be diagnosed and inspected across sessions.
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import sys
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.logging import get_logger

logger = get_logger()


class CrashReporter:
    """Captures unhandled exceptions, maintains session logs, and generates crash reports."""

    _instance: CrashReporter | None = None
    _lock = threading.RLock()

    def __init__(self, log_dir: Path | str | None = None) -> None:
        if log_dir:
            self.base_log_dir = Path(log_dir)
        else:
            # Default to workspace logs/ directory for easy inspection
            self.base_log_dir = Path.cwd() / "logs"

        self.sessions_dir = self.base_log_dir / "sessions"
        self.crash_dir = self.base_log_dir / "crash_reports"
        self.history_file = self.base_log_dir / "session_history.json"

        self.sessions_dir.mkdir(parents=True, exist_ok=True)
        self.crash_dir.mkdir(parents=True, exist_ok=True)

        self.session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.session_log_file = self.sessions_dir / f"session_{self.session_id}.log"
        self.start_time = datetime.now(timezone.utc).isoformat()

        self._record_session_start()
        self.install_hooks()

    @classmethod
    def get_instance(cls) -> CrashReporter:
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _record_session_start(self) -> None:
        """Record this run in session_history.json."""
        with self._lock:
            history = self.get_session_history()
            history.append({
                "session_id": self.session_id,
                "start_time": self.start_time,
                "end_time": None,
                "status": "running",
                "log_file": str(self.session_log_file),
                "errors_count": 0,
                "crash_report": None,
            })
            # Keep last 50 session entries
            trimmed = history[-50:]
            try:
                self.history_file.write_text(
                    json.dumps(trimmed, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception as e:
                logger.debug("Failed to record session start: %s", e)

    def record_session_end(self, exit_code: int = 0) -> None:
        """Mark session end in session_history.json."""
        with self._lock:
            history = self.get_session_history()
            for entry in reversed(history):
                if entry.get("session_id") == self.session_id:
                    entry["end_time"] = datetime.now(timezone.utc).isoformat()
                    entry["status"] = "exited_cleanly" if exit_code == 0 else f"exited_with_code_{exit_code}"
                    break
            try:
                self.history_file.write_text(
                    json.dumps(history[-50:], ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception as e:
                logger.debug("Failed to record session end: %s", e)

    def get_session_history(self) -> list[dict[str, Any]]:
        """Retrieve recent launch sessions."""
        with self._lock:
            if self.history_file.exists():
                try:
                    data = json.loads(self.history_file.read_text(encoding="utf-8"))
                    if isinstance(data, list):
                        return data
                except Exception:
                    return []
            return []

    def install_hooks(self) -> None:
        """Install global exception hooks for sys, threading, and asyncio."""
        sys.excepthook = self._handle_sys_exception
        threading.excepthook = self._handle_thread_exception

    def _handle_sys_exception(self, exc_type, exc_value, exc_traceback) -> None:
        """Global hook for uncaught exceptions in main thread."""
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return

        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        self.generate_crash_report(
            error_type="Uncaught System Exception",
            error_message=str(exc_value),
            traceback_str=tb_text,
        )
        sys.__excepthook__(exc_type, exc_value, exc_traceback)

    def _handle_thread_exception(self, args) -> None:
        """Global hook for uncaught exceptions in background threads."""
        tb_text = "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        self.generate_crash_report(
            error_type="Thread Exception",
            error_message=f"Thread '{args.thread.name}': {args.exc_value}",
            traceback_str=tb_text,
        )

    def generate_crash_report(
        self,
        error_type: str,
        error_message: str,
        traceback_str: str,
    ) -> Path:
        """Generate a structured crash report file on disk."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_file = self.crash_dir / f"crash_{timestamp}.json"
        log_file = self.crash_dir / f"crash_{timestamp}.log"

        report_data = {
            "session_id": self.session_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "error_type": error_type,
            "error_message": error_message,
            "system_info": {
                "os": platform.platform(),
                "python_version": sys.version,
                "executable": sys.executable,
                "pid": os.getpid(),
            },
            "traceback": traceback_str,
        }

        with self._lock:
            try:
                report_file.write_text(
                    json.dumps(report_data, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                log_file.write_text(
                    f"=== REN AI CRASH REPORT [{timestamp}] ===\n"
                    f"Error Type: {error_type}\n"
                    f"Message: {error_message}\n"
                    f"Session ID: {self.session_id}\n\n"
                    f"--- Traceback ---\n{traceback_str}\n",
                    encoding="utf-8",
                )
                logger.error("[CrashReporter] Crash report saved to %s", report_file)

                # Update session history
                history = self.get_session_history()
                for entry in reversed(history):
                    if entry.get("session_id") == self.session_id:
                        entry["status"] = "crashed"
                        entry["crash_report"] = str(report_file)
                        break
                self.history_file.write_text(
                    json.dumps(history[-50:], ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception as e:
                logger.critical("Failed to save crash report: %s", e)

        return report_file
