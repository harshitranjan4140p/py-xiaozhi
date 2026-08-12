"""Register local clock and countdown tools for the AI model."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import TimerService

logger = get_logger()


def register_time_tools(
    add_tool: Callable[[McpTool], None], service: TimerService
) -> None:
    tools = [
        McpTool(
            "self.time.get_current",
            (
                "Get the exact current local date, clock time, weekday, timezone, UTC "
                "offset, UTC time, and Unix timestamp from the user's computer. Always "
                "call this for questions involving now, today, tomorrow, the date, or time."
            ),
            PropertyList(),
            service.current_datetime,
        ),
        McpTool(
            "self.timer.start",
            (
                "Start a real countdown or reminder on the user's PC. Call this whenever "
                "the user asks for a timer, countdown, alarm after a duration, or reminder. "
                "The tool returns immediately and the PC alerts locally when time expires."
            ),
            PropertyList(
                [
                    Property(
                        "seconds",
                        PropertyType.INTEGER,
                        min_value=1,
                        max_value=604800,
                    ),
                    Property(
                        "label",
                        PropertyType.STRING,
                        default_value="Timer finished",
                    ),
                ]
            ),
            service.start_timer,
        ),
        McpTool(
            "self.timer.list",
            "List all countdown timers currently active on this computer.",
            PropertyList(),
            service.list_timers,
        ),
        McpTool(
            "self.timer.cancel",
            (
                "Cancel an active timer by its timer ID or exact label. Pass an empty value "
                "to cancel the most recently created timer."
            ),
            PropertyList(
                [
                    Property(
                        "timer_id_or_label", PropertyType.STRING, default_value=""
                    )
                ]
            ),
            service.cancel_timer,
        ),
    ]
    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d local clock/timer MCP tools", len(tools))
