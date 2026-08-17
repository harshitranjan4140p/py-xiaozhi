"""Tests for Ambient Visual Grounding and Screen Perception."""

import json
import pytest

from src.awareness.screen_grounding import WindowsUIGrounder, ScreenContext
from src.mcp.tools.capabilities.screen_grounding_tool import screen_get_active_context, screen_read_selection


def test_screen_context_dataclass():
    ctx = ScreenContext(
        app_name="code.exe",
        window_title="● main.py - Ren AI - Visual Studio Code",
        app_category="ide",
        active_file_or_tab="main.py",
        focused_summary="User is coding in code.exe, editing 'main.py'",
    )
    d = ctx.to_dict()
    assert d["app_category"] == "ide"
    assert d["active_file_or_tab"] == "main.py"


def test_screen_grounding_tool_execution(monkeypatch):
    monkeypatch.setattr(
        WindowsUIGrounder,
        "get_foreground_window_info",
        lambda: ("code.exe", "● broker.py - Ren AI - Visual Studio Code", 1234),
    )

    res_str = screen_get_active_context()
    data = json.loads(res_str)
    assert data["app_category"] == "ide"
    assert data["active_file_or_tab"] == "broker.py"
    assert "broker.py" in data["focused_summary"]


def test_browser_screen_grounding(monkeypatch):
    monkeypatch.setattr(
        WindowsUIGrounder,
        "get_foreground_window_info",
        lambda: ("chrome.exe", "GitHub - huangjunsen0406/py-xiaozhi - Google Chrome", 5678),
    )

    res_str = screen_get_active_context()
    data = json.loads(res_str)
    assert data["app_category"] == "browser"
    assert "GitHub" in data["active_file_or_tab"]
