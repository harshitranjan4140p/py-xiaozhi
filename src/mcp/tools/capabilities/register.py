"""Capability and tools overview for the AI."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from src.logging import get_logger
from src.mcp.tooling import McpTool, PropertyList

logger = get_logger()


def get_capabilities_overview(_args: dict[str, Any] | None = None) -> str:
    """Return a comprehensive catalog of all capabilities and tools available to the AI."""
    overview = {
        "assistant_capabilities": {
            "pc_and_hardware_control": [
                "Master volume control (set, get, mute, unmute)",
                "Per-app audio volume control (Spotify, Discord, games, browser)",
                "Monitor display brightness adjustment",
                "Game detection (Valorant, CS2, Fortnite, Steam, Genshin, etc.)",
                "Desktop open windows inspection, focus window, close window",
                "System overview (CPU, RAM, GPU temperatures, uptime)",
            ],
            "browser_and_messaging": [
                "Open websites and URLs in Brave Browser",
                "Send WhatsApp Web messages or links to contacts or phone numbers",
                "Multi-step compound workflow: zip files -> generate shareable link -> forward to WhatsApp contact",
            ],
            "file_system_and_everything_search": [
                "Whole-PC instant file and folder search using Voidtools Everything (es.exe)",
                "Read plain text, code, config, CSV, JSON, log files freely",
                "Write, edit, and delete files (always asking verbal confirmation first before proceeding)",
                "Create zip compressed archives of files and folders",
            ],
            "conversational_timers": [
                "Start countdown timers and alarms (AI speaks reminders directly with zero popups)",
                "List and cancel active timers",
            ],
            "persistent_memory": [
                "Remember and recall user facts, preferences, contact aliases, and instructions across sessions",
                "List and forget memories",
            ],
            "awareness_and_web": [
                "Web search (Tavily)",
                "Weather reports",
                "Read Gmail messages",
                "Camera photo capture & vision analysis",
                "Screenshot capture",
            ],
        }
    }
    return json.dumps(overview, ensure_ascii=False, indent=2)


def register_capability_tools(add_tool: Callable[[McpTool], None]) -> None:
    tool = McpTool(
        "self.capabilities.list_all",
        "List all built-in capabilities, PC control tools, browser automations, Everything search, timers, and persistent memory tools.",
        PropertyList(),
        get_capabilities_overview,
    )
    add_tool(tool)
    logger.info("Registered capability overview MCP tool")

    try:
        from src.mcp.tools.capabilities.gin_tools import register_gin_tools
        register_gin_tools(add_tool)
    except Exception as e:
        logger.warning("Failed to register GIN tools: %s", e)
