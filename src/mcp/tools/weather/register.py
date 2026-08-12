"""Register real weather MCP tools backed by Open-Meteo."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import get_forecast_payload, get_weather_payload

logger = get_logger()


def register_weather_tools(add_tool: Callable[[McpTool], None]) -> None:
    tools: list[McpTool] = [
        McpTool(
            "get_weather",
            (
                "Get real current weather for any city using Open-Meteo. Call this "
                "for current temperature, conditions, humidity, wind, or rain."
            ),
            PropertyList(
                [Property("city", PropertyType.STRING, default_value="New Delhi")]
            ),
            get_weather_payload,
        ),
        McpTool(
            "get_forecast",
            "Get a real 1-to-7-day weather forecast for any city using Open-Meteo.",
            PropertyList(
                [
                    Property(
                        "city", PropertyType.STRING, default_value="New Delhi"
                    ),
                    Property(
                        "days",
                        PropertyType.INTEGER,
                        default_value=3,
                        min_value=1,
                        max_value=7,
                    ),
                ]
            ),
            get_forecast_payload,
        ),
    ]
    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d real weather MCP tools", len(tools))
