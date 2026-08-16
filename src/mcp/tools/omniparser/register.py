"""Register OmniParser MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import OmniParserService

logger = get_logger()


def register_omniparser_tools(
    add_tool: Callable[[McpTool], None], service: OmniParserService | None = None
) -> None:
    svc = service or OmniParserService()

    tools = [
        McpTool(
            "self.omniparser.parse_screen",
            (
                "Parse the active desktop screen or window to identify all interactable buttons, text fields, "
                "icons, and UI elements with their bounding boxes and (x, y) coordinates."
            ),
            PropertyList(
                [
                    Property(
                        "label_types",
                        PropertyType.STRING,
                        default_value="all",
                    ),
                ]
            ),
            svc.parse_screen_payload,
        ),
        McpTool(
            "self.omniparser.click_element",
            "Click on a specific interactable UI element by its element_id returned from a previous parse_screen call.",
            PropertyList([Property("element_id", PropertyType.INTEGER)]),
            svc.click_element_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d OmniParser MCP tools", len(tools))
