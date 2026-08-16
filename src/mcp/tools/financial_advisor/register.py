"""Register Financial Advisor MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import FinancialAdvisorService

logger = get_logger()


def register_financial_advisor_tools(
    add_tool: Callable[[McpTool], None], service: FinancialAdvisorService | None = None
) -> None:
    svc = service or FinancialAdvisorService()

    tools = [
        McpTool(
            "self.finance.compound_interest",
            "Calculate future investment growth, compound interest, and milestone trajectories with monthly contributions.",
            PropertyList(
                [
                    Property("principal", PropertyType.INTEGER, default_value=1000),
                    Property("annual_rate_percent", PropertyType.INTEGER, default_value=8),
                    Property("years", PropertyType.INTEGER, default_value=10),
                    Property("monthly_contribution", PropertyType.INTEGER, default_value=100),
                ]
            ),
            svc.calculate_compound_interest_payload,
        ),
        McpTool(
            "self.finance.budget_allocation",
            "Calculate 50/30/20 and 70/20/10 monthly budget breakdowns based on income.",
            PropertyList(
                [
                    Property("monthly_income", PropertyType.INTEGER, default_value=5000),
                ]
            ),
            svc.calculate_budget_allocation_payload,
        ),
        McpTool(
            "self.finance.wealth_principles",
            "Retrieve core wealth-building principles (Naval Ravikant leverage, Bogleheads indexing, DCA, Rule of 72).",
            PropertyList(
                [
                    Property(
                        "topic",
                        PropertyType.STRING,
                        default_value="all",
                    ),
                ]
            ),
            svc.get_financial_principles_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Financial Advisor MCP tools registered (3 tools)")
