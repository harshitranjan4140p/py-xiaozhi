"""Ambient Visual Grounding & Real-Time Screen Perception for Ren AI.

Inspects active Windows application context, editor filenames, browser tabs, terminal commands,
and selected text directly via Windows APIs without requiring heavy blind screenshots.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
from dataclasses import asdict, dataclass
from typing import Any, Dict, Optional

import psutil

from src.logging import get_logger

logger = get_logger()


@dataclass
class ScreenContext:
    app_name: str
    window_title: str
    app_category: str  # 'ide', 'browser', 'terminal', 'communication', 'media', 'general'
    active_file_or_tab: Optional[str] = None
    url_or_repo: Optional[str] = None
    focused_summary: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class WindowsUIGrounder:
    """Perceives and grounds what the user is currently looking at on their screen."""

    @staticmethod
    def get_foreground_window_info() -> tuple[str, str, int]:
        """Returns (process_name, window_title, pid)."""
        if sys.platform != "win32":
            return ("unknown", "Non-Windows OS", 0)

        try:
            user32 = ctypes.windll.user32
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return ("unknown", "No active window", 0)

            # Get Title
            length = user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value

            # Get PID
            pid = ctypes.c_ulong()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))

            process_name = "unknown"
            if pid.value:
                try:
                    proc = psutil.Process(pid.value)
                    process_name = proc.name()
                except Exception:
                    pass

            return (process_name, title, pid.value)
        except Exception as e:
            logger.debug("Error getting foreground window info: %s", e)
            return ("unknown", "Error", 0)

    @classmethod
    def get_grounded_context(cls) -> ScreenContext:
        """Derives structured semantic context from foreground window."""
        process_name, title, pid = cls.get_foreground_window_info()
        p_lower = process_name.lower()
        t_lower = title.lower()

        # 1. IDEs & Code Editors (VS Code, Cursor, PyCharm, Sublime)
        if any(ide in p_lower for ide in ["code.exe", "cursor.exe", "pycharm", "sublime", "devenv.exe"]):
            active_file = None
            # Extract filename from title: "● main.py - Ren AI - Visual Studio Code"
            match = re.search(r"^[●\s]*([^\s\-]+\.[a-zA-Z0-9]+)", title)
            if match:
                active_file = match.group(1)

            summary = f"User is coding in {process_name}"
            if active_file:
                summary += f", editing '{active_file}'"

            return ScreenContext(
                app_name=process_name,
                window_title=title,
                app_category="ide",
                active_file_or_tab=active_file,
                focused_summary=summary,
            )

        # 2. Web Browsers (Chrome, Edge, Brave, Firefox)
        if any(b in p_lower for b in ["chrome.exe", "msedge.exe", "brave.exe", "firefox.exe"]):
            # Extract tab title / site
            tab_name = title.split(" - ")[0] if " - " in title else title
            return ScreenContext(
                app_name=process_name,
                window_title=title,
                app_category="browser",
                active_file_or_tab=tab_name,
                focused_summary=f"User is browsing in {process_name}: '{tab_name}'",
            )

        # 3. Terminals (PowerShell, CMD, Windows Terminal, ConEmu)
        if any(term in p_lower for term in ["windowsterminal.exe", "powershell.exe", "cmd.exe", "bash.exe"]):
            return ScreenContext(
                app_name=process_name,
                window_title=title,
                app_category="terminal",
                focused_summary=f"User is in terminal ({process_name}): '{title}'",
            )

        # 4. Communications (Discord, WhatsApp, Slack, Teams)
        if any(comm in p_lower for comm in ["discord.exe", "whatsapp.exe", "slack.exe", "teams.exe"]):
            return ScreenContext(
                app_name=process_name,
                window_title=title,
                app_category="communication",
                focused_summary=f"User is communicating on {process_name}",
            )

        # Default general application
        return ScreenContext(
            app_name=process_name,
            window_title=title,
            app_category="general",
            focused_summary=f"Foreground application: {process_name} ('{title}')",
        )

    @staticmethod
    def read_selected_text() -> str:
        """Reads highlighted text via clipboard buffer."""
        try:
            import pyperclip
            return pyperclip.paste() or ""
        except Exception:
            return ""
