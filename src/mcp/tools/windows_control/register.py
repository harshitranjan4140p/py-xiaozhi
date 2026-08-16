"""Register Windows and hardware control MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import WindowsControlService

logger = get_logger()


def register_windows_tools(
    add_tool: Callable[[McpTool], None], service: WindowsControlService | None = None
) -> None:
    svc = service or WindowsControlService()

    tools = [
        McpTool(
            "self.windows.get_volume",
            "Get the current Windows master volume and mute status.",
            PropertyList(),
            svc.get_volume_payload,
        ),
        McpTool(
            "self.windows.set_volume",
            "Set master audio volume (0-100) or adjust the volume of a specific application (e.g. spotify, chrome, discord).",
            PropertyList(
                [
                    Property("level", PropertyType.INTEGER, min_value=0, max_value=100),
                    Property("app_name", PropertyType.STRING, default_value=""),
                ]
            ),
            svc.set_volume_payload,
        ),
        McpTool(
            "self.windows.mute",
            "Mute the master audio output or a specific application (e.g. spotify, discord, game).",
            PropertyList([Property("app_name", PropertyType.STRING, default_value="")]),
            svc.mute_audio_payload,
        ),
        McpTool(
            "self.windows.unmute",
            "Unmute the master audio output or a specific application.",
            PropertyList([Property("app_name", PropertyType.STRING, default_value="")]),
            svc.unmute_audio_payload,
        ),
        McpTool(
            "self.windows.get_brightness",
            "Get the current display brightness percentage.",
            PropertyList(),
            svc.get_brightness_payload,
        ),
        McpTool(
            "self.windows.set_brightness",
            "Set display brightness (0-100).",
            PropertyList(
                [Property("level", PropertyType.INTEGER, min_value=0, max_value=100)]
            ),
            svc.set_brightness_payload,
        ),
        McpTool(
            "self.windows.get_running_games",
            "Check if any games or game platforms (Valorant, CS2, Fortnite, Steam, Genshin, etc.) are currently running.",
            PropertyList(),
            svc.get_running_games_payload,
        ),
        McpTool(
            "self.windows.list_open_windows",
            "List all open application windows on the desktop.",
            PropertyList(
                [
                    Property(
                        "limit",
                        PropertyType.INTEGER,
                        default_value=20,
                        min_value=1,
                        max_value=50,
                    )
                ]
            ),
            svc.list_open_windows_payload,
        ),
        McpTool(
            "self.windows.focus_window",
            "Bring a specific application or window to the foreground.",
            PropertyList([Property("title_or_process", PropertyType.STRING)]),
            svc.focus_window_payload,
        ),
        McpTool(
            "self.windows.close_window",
            "Close a specific open application window by title or process name.",
            PropertyList([Property("title_or_process", PropertyType.STRING)]),
            svc.close_window_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d Windows control MCP tools", len(tools))
