"""Register Context MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import ContextToolService

logger = get_logger()


def register_context_tools(
    add_tool: Callable[[McpTool], None],
    service: ContextToolService | None = None,
) -> None:
    svc = service or ContextToolService()

    tools = [
        McpTool(
            "self.context.get_master_context",
            (
                "Retrieve the full, unlimited master environment context, persona directives, PC specifications, "
                "installed apps, and comprehensive tool usage guidelines stored locally in config/master_context.md. "
                "Always call this on startup or when unclear about environment capabilities, rules, or preferences."
            ),
            PropertyList(),
            svc.get_master_context_payload,
        ),
        McpTool(
            "self.context.get_full_runtime_context",
            "Retrieve master context merged with live persistent memories, last command, and recent dialogue history.",
            PropertyList(),
            svc.get_full_runtime_context_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d Context MCP tools", len(tools))
