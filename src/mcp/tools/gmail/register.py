"""Register secure read-only Gmail tools."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import GmailService

logger = get_logger()


def register_gmail_tools(
    add_tool: Callable[[McpTool], None], service: GmailService | None = None
) -> None:
    gmail = service or GmailService()

    async def private_call(function, *args):
        # qasync's debug executor logs completed Future values. Gmail payloads
        # must never be included in that framework-level diagnostic output.
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gmail-private")
        try:
            return await asyncio.wrap_future(executor.submit(function, *args))
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    async def search(args):
        return await private_call(gmail.search_payload, args)

    async def read_message(args):
        return await private_call(gmail.read_message_payload, args)

    tools = [
        McpTool(
            "gmail.accounts",
            "Report whether the user's main and school Gmail accounts are securely connected. Never reveal stored credentials.",
            PropertyList(),
            gmail.accounts_payload,
            sensitive_result=True,
        ),
        McpTool(
            "gmail.search",
            "Search the user's Gmail inboxes over read-only IMAP TLS. Use Gmail-style search words such as sender names, subjects, 'is:unread', or 'has:attachment'. Never send, delete, archive, or mark mail as read.",
            PropertyList(
                [
                    Property("query", PropertyType.STRING, default_value=""),
                    Property("account", PropertyType.STRING, default_value="all"),
                    Property("unread_only", PropertyType.BOOLEAN, default_value=False),
                    Property("since_days", PropertyType.INTEGER, default_value=0, min_value=0, max_value=365),
                    Property("limit", PropertyType.INTEGER, default_value=5, min_value=1, max_value=10),
                ]
            ),
            search,
            sensitive_result=True,
        ),
        McpTool(
            "gmail.read_message",
            "Read one Gmail message returned by gmail.search using its account alias and UID. Attachments are listed but never downloaded or opened. Access is read-only.",
            PropertyList(
                [
                    Property("account", PropertyType.STRING),
                    Property("uid", PropertyType.STRING),
                ]
            ),
            read_message,
            sensitive_result=True,
        ),
        # Alias with self. prefix for consistent voice conductor resolution
        McpTool(
            "self.gmail.accounts",
            "Report whether the user's main and school Gmail accounts are securely connected. Never reveal stored credentials.",
            PropertyList(),
            gmail.accounts_payload,
            sensitive_result=True,
        ),
        McpTool(
            "self.gmail.search",
            "Search the user's Gmail inboxes over read-only IMAP TLS. Use Gmail-style search words such as sender names, subjects, 'is:unread', or 'has:attachment'. Never send, delete, archive, or mark mail as read.",
            PropertyList(
                [
                    Property("query", PropertyType.STRING, default_value=""),
                    Property("account", PropertyType.STRING, default_value="all"),
                    Property("unread_only", PropertyType.BOOLEAN, default_value=False),
                    Property("since_days", PropertyType.INTEGER, default_value=0, min_value=0, max_value=365),
                    Property("limit", PropertyType.INTEGER, default_value=5, min_value=1, max_value=10),
                ]
            ),
            search,
            sensitive_result=True,
        ),
        McpTool(
            "self.gmail.read_message",
            "Read one Gmail message returned by gmail.search using its account alias and UID. Attachments are listed but never downloaded or opened. Access is read-only.",
            PropertyList(
                [
                    Property("account", PropertyType.STRING),
                    Property("uid", PropertyType.STRING),
                ]
            ),
            read_message,
            sensitive_result=True,
        ),
    ]
    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d secure read-only Gmail tools (including aliases)", len(tools))
