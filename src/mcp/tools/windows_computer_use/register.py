"""Register Windows Computer Use MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import WindowsComputerUseService

logger = get_logger()


def register_computer_use_tools(
    add_tool: Callable[[McpTool], None], service: WindowsComputerUseService | None = None
) -> None:
    svc = service or WindowsComputerUseService()

    tools = [
        McpTool(
            "self.computer_use.click",
            "Click the mouse at specified (x, y) coordinates on the desktop. Supports single/double click and left/right button.",
            PropertyList(
                [
                    Property("x", PropertyType.INTEGER),
                    Property("y", PropertyType.INTEGER),
                    Property("button", PropertyType.STRING, default_value="left"),
                    Property("double", PropertyType.BOOLEAN, default_value=False),
                ]
            ),
            svc.click_payload,
        ),
        McpTool(
            "self.computer_use.type_text",
            "Type arbitrary text into the currently active desktop window with optional Enter press.",
            PropertyList(
                [
                    Property("text", PropertyType.STRING),
                    Property("press_enter", PropertyType.BOOLEAN, default_value=False),
                ]
            ),
            svc.type_text_payload,
        ),
        McpTool(
            "self.computer_use.hotkey",
            "Trigger a keyboard shortcut combination (e.g. 'ctrl+c', 'ctrl+v', 'alt+tab', 'win+d', 'win+r', 'enter', 'esc').",
            PropertyList([Property("keys", PropertyType.STRING)]),
            svc.hotkey_payload,
        ),
        McpTool(
            "self.computer_use.scroll",
            "Scroll the active window mouse wheel up or down.",
            PropertyList(
                [
                    Property("direction", PropertyType.STRING, default_value="down"),
                    Property("amount", PropertyType.INTEGER, default_value=3),
                ]
            ),
            svc.scroll_payload,
        ),
        McpTool(
            "self.computer_use.active_window_info",
            "Retrieve foreground window title, screen resolution, and current mouse cursor position.",
            PropertyList([]),
            svc.active_window_info_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d Windows Computer Use MCP tools", len(tools))
