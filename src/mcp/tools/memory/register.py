"""Register persistent memory MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import MemoryToolService

logger = get_logger()


def register_memory_tools(
    add_tool: Callable[[McpTool], None], service: MemoryToolService | None = None
) -> None:
    svc = service or MemoryToolService()

    tools = [
        McpTool(
            "self.memory.save",
            (
                "Save a fact, preference, user info, or instruction into local persistent memory on this PC. "
                "Call this whenever the user says 'remember this', tells you their preferences/details, "
                "or wants information stored across sessions."
            ),
            PropertyList(
                [
                    Property("content", PropertyType.STRING),
                    Property(
                        "category",
                        PropertyType.STRING,
                        default_value="user_preference",
                    ),
                    Property("key", PropertyType.STRING, default_value=""),
                ]
            ),
            svc.save_memory_payload,
        ),
        McpTool(
            "self.memory.remember",
            "Alias for self.memory.save to store persistent memories.",
            PropertyList(
                [
                    Property("content", PropertyType.STRING),
                    Property(
                        "category",
                        PropertyType.STRING,
                        default_value="user_preference",
                    ),
                ]
            ),
            svc.save_memory_payload,
        ),
        McpTool(
            "self.memory.recall",
            (
                "Search and recall facts, user preferences, instructions, or past context from local persistent memory. "
                "Always call this whenever asked about past conversations, remembered facts, user preferences, or details."
            ),
            PropertyList(
                [
                    Property("query", PropertyType.STRING, default_value=""),
                    Property("category", PropertyType.STRING, default_value=""),
                    Property(
                        "limit",
                        PropertyType.INTEGER,
                        default_value=10,
                        min_value=1,
                        max_value=30,
                    ),
                ]
            ),
            svc.recall_memory_payload,
        ),
        McpTool(
            "self.memory.forget",
            "Delete or forget a specific memory by its ID or content text.",
            PropertyList(
                [Property("memory_id_or_content", PropertyType.STRING)]
            ),
            svc.forget_memory_payload,
        ),
        McpTool(
            "self.memory.list_all",
            "List all facts, preferences, and notes stored in local persistent memory on this computer.",
            PropertyList(
                [
                    Property(
                        "limit",
                        PropertyType.INTEGER,
                        default_value=30,
                        min_value=1,
                        max_value=50,
                    )
                ]
            ),
            svc.list_all_payload,
        ),
        McpTool(
            "self.memory.get_recent_history",
            (
                "Get the recent conversation dialogue history across all sessions. "
                "Always call this when the user asks 'what did I just say?', 'what was our last topic?', "
                "or asks about prior conversation context."
            ),
            PropertyList(
                [
                    Property(
                        "limit",
                        PropertyType.INTEGER,
                        default_value=10,
                        min_value=1,
                        max_value=30,
                    )
                ]
            ),
            svc.get_recent_history_payload,
        ),
        McpTool(
            "self.memory.get_last_command",
            "Get the exact previous command or question that the user gave in the previous conversation.",
            PropertyList(),
            svc.get_last_command_payload,
        ),
        McpTool(
            "self.memory.context",
            "Get structured overview of recent dialogue context and stored user facts.",
            PropertyList(),
            svc.get_context_payload,
        ),
        McpTool(
            "self.memory.save_contact",
            "Save a person's contact name, phone number, and relationship into persistent memory.",
            PropertyList(
                [
                    Property("name", PropertyType.STRING),
                    Property("phone", PropertyType.STRING),
                    Property("relationship", PropertyType.STRING, default_value=""),
                ]
            ),
            svc.save_contact_payload,
        ),
        McpTool(
            "self.memory.get_contact",
            "Lookup contact phone number and details by person name from persistent memory.",
            PropertyList(
                [Property("name", PropertyType.STRING, default_value="")]
            ),
            svc.get_contact_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d persistent memory MCP tools", len(tools))
