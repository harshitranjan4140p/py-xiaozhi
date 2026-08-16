"""Register External MCP Server Bridge tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import ExternalMcpBridgeService

logger = get_logger()


def register_external_mcp_tools(
    add_tool: Callable[[McpTool], None], service: ExternalMcpBridgeService | None = None
) -> None:
    svc = service or ExternalMcpBridgeService()

    tools = [
        McpTool(
            "self.mcp_hub.list_servers",
            "List all registered standard external MCP servers (e.g. GitHub, Filesystem, Fetch, Spotify) connected to the Central Hub.",
            PropertyList([]),
            svc.list_servers_payload,
        ),
        McpTool(
            "self.mcp_hub.register_server",
            "Register a new external MCP server from awesome-mcp-servers by command and arguments.",
            PropertyList(
                [
                    Property("server_name", PropertyType.STRING),
                    Property("command", PropertyType.STRING),
                ]
            ),
            svc.register_server_payload,
        ),
        McpTool(
            "self.mcp_hub.call_tool",
            "Execute a tool on an external MCP server (proxies the JSON-RPC request to the target server).",
            PropertyList(
                [
                    Property("server_name", PropertyType.STRING),
                    Property("tool_name", PropertyType.STRING),
                ]
            ),
            svc.call_tool_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d External MCP Bridge tools", len(tools))
