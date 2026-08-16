"""Register Mudslide Headless WhatsApp MCP Tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import MudslideWhatsAppService

logger = get_logger()


def register_whatsapp_mudslide_tools(
    add_tool: Callable[[McpTool], None], service: MudslideWhatsAppService | None = None
) -> None:
    svc = service or MudslideWhatsAppService()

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
            svc.send_message_payload,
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
            svc.send_file_payload,
        ),
        McpTool(
            "self.whatsapp.send_voice_note",
            "Synthesize a spoken voice note in Ren's voice and send it as a native audio message to a recipient, phone number, or 'me'.",
            PropertyList(
                [
                    Property("recipient", PropertyType.STRING),
                    Property("text", PropertyType.STRING),
                ]
            ),
            svc.send_voice_note_payload,
        ),
        McpTool(
            "self.whatsapp.status",
            "Check if WhatsApp is linked and logged in via Mudslide.",
            PropertyList([]),
            svc.get_status_payload,
        ),
        McpTool(
            "self.whatsapp.login",
            "Open a QR code terminal to link your WhatsApp account as a companion device.",
            PropertyList([]),
            svc.launch_login_prompt,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered 5 Headless WhatsApp Mudslide MCP tools")
