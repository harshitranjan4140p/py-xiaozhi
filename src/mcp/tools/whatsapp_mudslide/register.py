"""Register Mudslide Headless WhatsApp MCP Tools with non-blocking async thread execution."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType
from .service import MudslideWhatsAppService

logger = get_logger()


def register_whatsapp_mudslide_tools(
    add_tool: Callable[[McpTool], None], service: MudslideWhatsAppService | None = None
) -> None:
    svc = service or MudslideWhatsAppService()

    async def _async_call(func: Callable, *args):
        """Execute Mudslide CLI subprocesses in background thread pool to prevent WebSocket stalling."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, func, *args)

    async def handle_send(args):
        return await _async_call(svc.send_message_payload, args)

    async def handle_send_file(args):
        return await _async_call(svc.send_file_payload, args)

    async def handle_send_voice_note(args):
        return await _async_call(svc.send_voice_note_payload, args)

    async def handle_send_screenshot(args):
        return await _async_call(svc.send_screenshot_payload, args)

    async def handle_send_link(args):
        return await _async_call(svc.send_link_payload, args)

    async def handle_status(args=None):
        return await _async_call(svc.get_status_payload, args)

    async def handle_login(args=None):
        return await _async_call(svc.launch_login_prompt, args)

    async def handle_inbox_summary(args=None):
        return await _async_call(svc.inbound.inbox_summary_payload, args)

    tools = [
        McpTool(
            "self.whatsapp.send",
            "Send a WhatsApp message silently in the background to a contact name, phone number, or 'me' using Mudslide multi-device protocol.",
            PropertyList(
                [
                    Property("recipient", PropertyType.STRING),
                    Property("message", PropertyType.STRING),
                ]
            ),
            handle_send,
        ),
        McpTool(
            "self.whatsapp.send_file",
            "Send a document, image, or zip file directly via WhatsApp in the background.",
            PropertyList(
                [
                    Property("recipient", PropertyType.STRING),
                    Property("file_path", PropertyType.STRING),
                    Property("caption", PropertyType.STRING, default_value=""),
                ]
            ),
            handle_send_file,
        ),
        McpTool(
            "self.whatsapp.send_voice_note",
            "Synthesize a spoken voice note in Ren's neural voice and send it as a native WhatsApp audio message to a recipient, phone number, or 'me'.",
            PropertyList(
                [
                    Property("recipient", PropertyType.STRING),
                    Property("text", PropertyType.STRING),
                    Property("voice", PropertyType.STRING, default_value="en-US-AnaNeural"),
                ]
            ),
            handle_send_voice_note,
        ),
        McpTool(
            "self.whatsapp.send_screenshot",
            (
                "Capture the user's desktop screen and immediately send it as an image on WhatsApp to a recipient name, phone number, or 'me'. "
                "Call this tool whenever the user says 'Send screenshot on WhatsApp', 'Share my screen on WhatsApp', or similar."
            ),
            PropertyList(
                [
                    Property("recipient", PropertyType.STRING, default_value="me"),
                    Property("caption", PropertyType.STRING, default_value="📸 Screenshot from my desktop"),
                ]
            ),
            handle_send_screenshot,
        ),
        McpTool(
            "self.whatsapp.send_link",
            "Send a formatted URL or website link with preview description to a WhatsApp contact.",
            PropertyList(
                [
                    Property("recipient", PropertyType.STRING, default_value="me"),
                    Property("url", PropertyType.STRING),
                    Property("caption", PropertyType.STRING, default_value=""),
                ]
            ),
            handle_send_link,
        ),
        McpTool(
            "self.whatsapp.status",
            "Check if WhatsApp is linked and logged in via Mudslide.",
            PropertyList([]),
            handle_status,
        ),
        McpTool(
            "self.whatsapp.login",
            "Open a QR code terminal to link your WhatsApp account as a companion device.",
            PropertyList([]),
            handle_login,
        ),
        McpTool(
            "self.whatsapp.inbox_summary",
            "Read recent incoming WhatsApp messages from contacts or summarize what someone messaged you.",
            PropertyList(
                [
                    Property("contact", PropertyType.STRING, default_value=""),
                    Property("limit", PropertyType.INTEGER, default_value=5, min_value=1, max_value=20),
                ]
            ),
            handle_inbox_summary,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d non-blocking Headless WhatsApp Mudslide MCP tools", len(tools))
