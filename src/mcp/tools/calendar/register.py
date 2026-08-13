"""Register read-only calendar tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import CalendarService

logger = get_logger()


def register_calendar_tools(add_tool: Callable[[McpTool], None]) -> None:
    service = CalendarService()
    account = Property("account", PropertyType.STRING, default_value="all")
    limit = Property("limit", PropertyType.INTEGER, default_value=20)
    tools = [
        McpTool(
            "calendar.accounts",
            "Report whether Ren's main and school read-only Google calendars are connected.",
            PropertyList(),
            service.accounts_payload,
        ),
        McpTool(
            "calendar.upcoming",
            "List upcoming events from the user's read-only Google calendars.",
            PropertyList(
                [account, Property("days", PropertyType.INTEGER, default_value=7), limit]
            ),
            service.upcoming_payload,
            sensitive_result=True,
        ),
        McpTool(
            "calendar.search",
            "Search upcoming read-only Google calendar events by title, location, or description.",
            PropertyList(
                [
                    Property("query", PropertyType.STRING),
                    account,
                    Property("days", PropertyType.INTEGER, default_value=90),
                    limit,
                ]
            ),
            service.search_payload,
            sensitive_result=True,
        ),
    ]
    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d read-only calendar MCP tools", len(tools))
