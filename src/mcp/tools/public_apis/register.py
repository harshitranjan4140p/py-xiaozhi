"""Register Public APIs MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import PublicApiService

logger = get_logger()


def register_public_api_tools(
    add_tool: Callable[[McpTool], None], service: PublicApiService | None = None
) -> None:
    svc = service or PublicApiService()

    tools = [
        McpTool(
            "self.public_api.crypto_price",
            "Fetch real-time cryptocurrency prices (Bitcoin, Ethereum, Solana, Doge, etc.) in USD and INR.",
            PropertyList(
                [
                    Property(
                        "symbol",
                        PropertyType.STRING,
                        default_value="btc",
                    ),
                ]
            ),
            svc.get_crypto_price_payload,
        ),
        McpTool(
            "self.public_api.currency_convert",
            "Convert monetary amounts between currencies (USD, EUR, INR, GBP, JPY, CAD) using live exchange rates.",
            PropertyList(
                [
                    Property("amount", PropertyType.INTEGER, default_value=1),
                    Property("from_currency", PropertyType.STRING, default_value="USD"),
                    Property("to_currency", PropertyType.STRING, default_value="INR"),
                ]
            ),
            svc.convert_currency_payload,
        ),
        McpTool(
            "self.public_api.word_definition",
            "Look up word definitions, phonetics, part of speech, and synonyms in English.",
            PropertyList(
                [
                    Property("word", PropertyType.STRING),
                ]
            ),
            svc.get_word_definition_payload,
        ),
        McpTool(
            "self.public_api.tech_news",
            "Fetch the top trending technology and hacker news headlines.",
            PropertyList(
                [
                    Property("limit", PropertyType.INTEGER, default_value=5),
                ]
            ),
            svc.get_tech_news_payload,
        ),
        McpTool(
            "self.public_api.network_diagnostic",
            "Inspect public IP address, ISP provider, and geolocation diagnostics.",
            PropertyList([]),
            svc.get_network_info_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Public API MCP tools registered (5 tools)")
