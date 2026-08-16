"""Register Security & Code Auditor MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import SecurityAuditService

logger = get_logger()


def register_security_audit_tools(
    add_tool: Callable[[McpTool], None], service: SecurityAuditService | None = None
) -> None:
    svc = service or SecurityAuditService()

    tools = [
        McpTool(
            "self.security.audit_code",
            "Audit local source code files or snippets for hardcoded secrets, SQL injection, dangerous eval/exec, and XSS.",
            PropertyList(
                [
                    Property(
                        "file_path",
                        PropertyType.STRING,
                        default_value="",
                    ),
                    Property(
                        "code",
                        PropertyType.STRING,
                        default_value="",
                    ),
                ]
            ),
            svc.audit_source_code_payload,
        ),
        McpTool(
            "self.security.audit_website",
            "Inspect web endpoints for HTTPS encryption, HSTS, CSP, X-Frame-Options, and security headers.",
            PropertyList(
                [
                    Property("url", PropertyType.STRING),
                ]
            ),
            svc.audit_website_security_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Security Audit MCP tools registered (2 tools)")
