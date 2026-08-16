"""Register Quality of Life (QoL) MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import QoLService

logger = get_logger()


def register_qol_tools(
    add_tool: Callable[[McpTool], None], service: QoLService | None = None
) -> None:
    svc = service or QoLService()

    tools = [
        McpTool(
            "self.system.health",
            "Inspect live PC hardware diagnostics: CPU usage, RAM utilization, Disk storage availability, and battery.",
            PropertyList([]),
            svc.get_system_health_payload,
        ),
        McpTool(
            "self.system.convert_units",
            "Convert values across Temperature (C/F), Digital Storage (MB/GB/TB), Length (m/km/miles), and Weight (kg/lbs).",
            PropertyList(
                [
                    Property("value", PropertyType.INTEGER, default_value=1),
                    Property("from_unit", PropertyType.STRING),
                    Property("to_unit", PropertyType.STRING),
                ]
            ),
            svc.convert_units_payload,
        ),
        McpTool(
            "self.system.get_recent_logs",
            "Fetch recent application log entries to diagnose issues, warnings, and errors.",
            PropertyList(
                [
                    Property("lines", PropertyType.INTEGER, default_value=30),
                ]
            ),
            svc.get_recent_logs_payload,
        ),
        McpTool(
            "self.system.get_crash_reports",
            "Inspect recorded crash reports and previous launch session statuses.",
            PropertyList([]),
            svc.get_crash_reports_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Quality of Life (QoL) MCP tools registered (4 tools)")
