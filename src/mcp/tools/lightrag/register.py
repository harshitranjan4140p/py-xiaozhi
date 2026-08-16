"""Register LightRAG MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import LightRAGService

logger = get_logger()


def register_lightrag_tools(
    add_tool: Callable[[McpTool], None], service: LightRAGService | None = None
) -> None:
    svc = service or LightRAGService()

    tools = [
        McpTool(
            "self.lightrag.index_document",
            "Index a local file, codebase snippet, or text document into the LightRAG knowledge graph.",
            PropertyList(
                [
                    Property("file_path_or_text", PropertyType.STRING),
                    Property(
                        "doc_name",
                        PropertyType.STRING,
                        default_value="",
                    ),
                ]
            ),
            svc.index_document_payload,
        ),
        McpTool(
            "self.lightrag.query",
            "Query the LightRAG knowledge graph to retrieve contextual relationships and document knowledge.",
            PropertyList(
                [
                    Property("query", PropertyType.STRING),
                    Property(
                        "mode",
                        PropertyType.STRING,
                        default_value="hybrid",
                    ),
                ]
            ),
            svc.query_payload,
        ),
        McpTool(
            "self.lightrag.list_indexed_docs",
            "List all indexed documentation, code files, and notes in the LightRAG graph store.",
            PropertyList([]),
            svc.list_indexed_docs_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d LightRAG MCP tools", len(tools))
