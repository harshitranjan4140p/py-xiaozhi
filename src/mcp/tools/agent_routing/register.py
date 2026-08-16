"""Register hierarchical agent routing MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import AgentRoutingService

logger = get_logger()


def register_agent_routing_tools(
    add_tool: Callable[[McpTool], None],
    service: AgentRoutingService | None = None,
) -> None:
    svc = service or AgentRoutingService()

    tools = [
        McpTool(
            "self.agent.delegate_deep_task",
            (
                "Delegate a heavy, slow, or deep reasoning/research task to the secondary cloud reasoning agent "
                "(Ren Assistance). Always call this when a task requires deep multi-step logic, code architecture, "
                "or extensive analysis, so the voice conversation remains fast and unblocked."
            ),
            PropertyList(
                [
                    Property("prompt", PropertyType.STRING),
                    Property(
                        "task_type",
                        PropertyType.STRING,
                        default_value="deep_reasoning",
                    ),
                    Property("context", PropertyType.STRING, default_value=""),
                ]
            ),
            svc.delegate_deep_task_payload,
        ),
        McpTool(
            "self.agent.get_task_status",
            "Check the progress or retrieve the completed result of a delegated deep reasoning task by its task_id.",
            PropertyList([Property("task_id", PropertyType.STRING)]),
            svc.get_task_status_payload,
        ),
        McpTool(
            "self.agent.list_recent_tasks",
            "List recent deep reasoning tasks and their completion status.",
            PropertyList(
                [
                    Property(
                        "limit",
                        PropertyType.INTEGER,
                        default_value=5,
                        min_value=1,
                        max_value=20,
                    )
                ]
            ),
            svc.list_recent_tasks_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d hierarchical agent routing MCP tools", len(tools))
