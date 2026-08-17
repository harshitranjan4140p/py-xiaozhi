"""MCP Tools for Ambient Visual Grounding and Active Screen Perception."""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Optional

from src.awareness.screen_grounding import WindowsUIGrounder
from src.logging import get_logger
from src.mcp.tooling import McpTool, PropertyList

logger = get_logger()


def screen_get_active_context(args: Optional[Dict[str, Any]] = None) -> str:
    """Perceive what application, editor file, or browser tab the user is currently looking at.
    
    Call whenever the user asks 'what's on my screen', 'fix this error', or references current work.
    """
    try:
        ctx = WindowsUIGrounder.get_grounded_context()
        return json.dumps(ctx.to_dict(), ensure_ascii=False)
    except Exception as e:
        logger.error("Error in screen_get_active_context: %s", e, exc_info=True)
        return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


def screen_read_selection(args: Optional[Dict[str, Any]] = None) -> str:
    """Read the text currently highlighted or copied on screen."""
    try:
        text = WindowsUIGrounder.read_selected_text()
        return json.dumps({"selection": text, "length": len(text)}, ensure_ascii=False)
    except Exception as e:
        logger.error("Error in screen_read_selection: %s", e, exc_info=True)
        return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)


def register_screen_grounding_tools(add_tool: Callable[[McpTool], None]) -> None:
    """Register screen perception tools in MCP Server."""
    tool_ctx = McpTool(
        "screen.get_active_context",
        "Inspect active foreground window, IDE filename, browser tab, or terminal context in real time.",
        PropertyList(),
        screen_get_active_context,
    )
    add_tool(tool_ctx)

    tool_sel = McpTool(
        "screen.read_selection",
        "Read currently highlighted or selected text from user screen.",
        PropertyList(),
        screen_read_selection,
    )
    add_tool(tool_sel)
