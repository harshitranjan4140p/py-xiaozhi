"""Register the bounded Codex CLI tool."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import CodexCliService

logger = get_logger()


def register_codex_tools(add_tool: Callable[[McpTool], None]) -> None:
    service = CodexCliService()
    add_tool(
        McpTool(
            "codex.inspect_project",
            (
                "Ask the official Codex CLI to explain, inspect, or audit the Ren AI source workspace. "
                "This integration is deliberately read-only and ephemeral: it cannot edit files, "
                "install software, or run an unrestricted PC command. Use only when the user explicitly "
                "asks Codex about this project or its code."
            ),
            PropertyList([Property("request", PropertyType.STRING)]),
            service.inspect_project,
            sensitive_result=True,
        )
    )
    logger.info("Registered bounded read-only Codex CLI MCP tool")
