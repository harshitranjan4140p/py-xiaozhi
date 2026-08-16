"""Register Browser-use MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import BrowserUseService

logger = get_logger()


def register_browser_use_tools(
    add_tool: Callable[[McpTool], None], service: BrowserUseService | None = None
) -> None:
    svc = service or BrowserUseService()

    tools = [
        McpTool(
            "self.browser_use.run_task",
            (
                "Run an autonomous multi-step web agent session to navigate websites, research questions, "
                "fill forms, or extract web data. Specify task_prompt describing the objective."
            ),
            PropertyList(
                [
                    Property("task_prompt", PropertyType.STRING),
                    Property(
                        "max_steps",
                        PropertyType.INTEGER,
                        default_value=10,
                        min_value=1,
                        max_value=30,
                    ),
                    Property(
                        "headless",
                        PropertyType.BOOLEAN,
                        default_value=True,
                    ),
                ]
            ),
            svc.run_task_payload,
        ),
        McpTool(
            "self.browser_use.extract_page_content",
            "Fetch, render, and extract structured textual content and information from any web page URL.",
            PropertyList([Property("url", PropertyType.STRING)]),
            svc.extract_page_content_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d Browser-use MCP tools", len(tools))
