"""Register read-only PC awareness tools."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import PCService

logger = get_logger()


def register_pc_tools(
    add_tool: Callable[[McpTool], None], service: PCService | None = None
) -> None:
    pc = service or PCService()

    async def private_call(function, *args):
        # Keep file contents and window metadata out of qasync debug messages.
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pc-private")
        try:
            return await asyncio.wrap_future(executor.submit(function, *args))
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    async def list_directory(args):
        return await private_call(pc.list_directory_payload, args)

    async def search_files(args):
        return await private_call(pc.search_files_payload, args)

    async def read_text(args):
        return await private_call(pc.read_text_payload, args)

    async def overview(args):
        return await private_call(pc.overview_payload, args)

    async def temperatures(args):
        return await private_call(pc.temperatures_payload, args)

    async def top_processes(args):
        return await private_call(pc.top_processes_payload, args)

    async def screen_context(args):
        return await private_call(pc.screen_context_payload, args)

    async def activity_context(_args):
        from src.awareness.activity import WindowsActivityDetector

        snapshot = WindowsActivityDetector().snapshot()
        import json

        return json.dumps(snapshot.as_dict(), ensure_ascii=False)

    tools = [
        McpTool(
            "self.system.overview",
            "Read the current PC's CPU, RAM, disk, GPU, network totals, and uptime. Call this for Task Manager-style system status.",
            PropertyList(),
            overview,
        ),
        McpTool(
            "self.system.top_processes",
            "List the processes currently using the most CPU or memory. This is read-only and does not expose command-line secrets.",
            PropertyList(
                [
                    Property("sort_by", PropertyType.STRING, default_value="cpu"),
                    Property("limit", PropertyType.INTEGER, default_value=10, min_value=1, max_value=25),
                ]
            ),
            top_processes,
        ),
        McpTool(
            "self.system.temperatures",
            "Read NVIDIA GPU temperature and any available CPU/system temperature sensors. Explain clearly when Windows cannot provide an exact CPU package temperature.",
            PropertyList(),
            temperatures,
        ),
        McpTool(
            "self.screen.get_context",
            "Read the active and visible Windows application titles without capturing pixels. For visual screen contents, call take_screenshot only when the user asks you to look at the screen.",
            PropertyList([Property("limit", PropertyType.INTEGER, default_value=20, min_value=1, max_value=40)]),
            screen_context,
            sensitive_result=True,
        ),
        McpTool(
            "self.system.activity_context",
            "Read Ren's local quiet-mode context: whether the user is available, watching media, playing Valorant, or using a call application's microphone. This uses Windows metadata and never captures a screenshot.",
            PropertyList(),
            activity_context,
            sensitive_result=True,
        ),
        McpTool(
            "self.files.allowed_roots",
            "Show which parts of the PC Ren AI can inspect and the read-only privacy protections in force.",
            PropertyList(),
            pc.allowed_roots_payload,
        ),
        McpTool(
            "self.files.list_directory",
            "List files and folders at an explicit local path. Read-only; credential and private application-data locations are blocked.",
            PropertyList(
                [
                    Property("path", PropertyType.STRING),
                    Property("limit", PropertyType.INTEGER, default_value=50, min_value=1, max_value=100),
                ]
            ),
            list_directory,
            sensitive_result=True,
        ),
        McpTool(
            "self.files.search",
            "Search allowed PC locations by file name or wildcard. Use an optional explicit root to make searches faster. This never searches credential stores or secret files.",
            PropertyList(
                [
                    Property("query", PropertyType.STRING),
                    Property("root", PropertyType.STRING, default_value=""),
                    Property("limit", PropertyType.INTEGER, default_value=20, min_value=1, max_value=50),
                ]
            ),
            search_files,
            sensitive_result=True,
        ),
        McpTool(
            "self.files.read_text",
            "Read a bounded portion of an explicit plain-text, source-code, CSV, JSON, configuration, or log file. Read-only; secrets and private application data are blocked.",
            PropertyList(
                [
                    Property("path", PropertyType.STRING),
                    Property("max_chars", PropertyType.INTEGER, default_value=10000, min_value=500, max_value=24000),
                ]
            ),
            read_text,
            sensitive_result=True,
        ),
    ]
    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d read-only PC awareness tools", len(tools))
