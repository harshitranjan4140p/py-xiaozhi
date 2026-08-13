"""Register AI-callable public web tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import read_web_page, search_web

logger = get_logger()


def register_web_tools(add_tool: Callable[[McpTool], None]) -> None:
    tools = [
        McpTool(
            "web.search",
            (
                "Search the live public internet. Prefer the securely configured Tavily "
                "search service and automatically fall back to DDGS. Always call this for "
                "current news, recent events, changing facts, live information, unfamiliar "
                "topics, or when the user explicitly asks you to search online. Return the "
                "sources used in your spoken answer. Set search_type to 'news' for news and "
                "'text' for general web results."
            ),
            PropertyList(
                [
                    Property("query", PropertyType.STRING),
                    Property(
                        "search_type", PropertyType.STRING, default_value="text"
                    ),
                    Property(
                        "max_results",
                        PropertyType.INTEGER,
                        default_value=5,
                        min_value=1,
                        max_value=8,
                    ),
                ]
            ),
            search_web,
        ),
        McpTool(
            "web.read_page",
            (
                "Read a specific public HTTP or HTTPS page, normally after web.search. When "
                "Tavily is configured this uses advanced rendered extraction, which can read "
                "many JavaScript-heavy pages; it falls back to a guarded local text reader. "
                "Localhost, private-network addresses, credentials, downloads, and oversized "
                "pages are blocked for safety."
            ),
            PropertyList([Property("url", PropertyType.STRING)]),
            read_web_page,
        ),
    ]
    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d public web MCP tools", len(tools))
