"""Register Mem0 Memory MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import Mem0MemoryService

logger = get_logger()


def register_mem0_tools(
    add_tool: Callable[[McpTool], None], service: Mem0MemoryService | None = None
) -> None:
    svc = service or Mem0MemoryService()

    tools = [
        McpTool(
            "self.mem0.add_memory",
            (
                "Save a user fact, preference, habit, or contextual memory to the intelligent long-term memory layer "
                "so it is remembered across all future conversations."
            ),
            PropertyList(
                [
                    Property("content", PropertyType.STRING),
                    Property(
                        "user_id",
                        PropertyType.STRING,
                        default_value="default_user",
                    ),
                ]
            ),
            svc.add_memory_payload,
        ),
        McpTool(
            "self.mem0.search_memories",
            "Search relevant user memories, facts, and past topics using a semantic query.",
            PropertyList(
                [
                    Property("query", PropertyType.STRING),
                    Property(
                        "limit",
                        PropertyType.INTEGER,
                        default_value=5,
                        min_value=1,
                        max_value=20,
                    ),
                ]
            ),
            svc.search_memories_payload,
        ),
        McpTool(
            "self.mem0.get_all_memories",
            "Retrieve all saved long-term memories and profile facts stored in the memory layer.",
            PropertyList(
                [
                    Property(
                        "limit",
                        PropertyType.INTEGER,
                        default_value=20,
                        min_value=1,
                        max_value=100,
                    ),
                ]
            ),
            svc.get_all_memories_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d Mem0 Memory MCP tools", len(tools))
