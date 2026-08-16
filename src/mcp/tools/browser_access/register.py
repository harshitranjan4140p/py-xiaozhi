"""Register Browser and Workflow MCP tools."""

from __future__ import annotations

from collections.abc import Callable

from src.logging import get_logger
from src.mcp.tooling import McpTool, Property, PropertyList, PropertyType

from .service import BrowserAccessService

logger = get_logger()


def register_browser_tools(
    add_tool: Callable[[McpTool], None], service: BrowserAccessService | None = None
) -> None:
    svc = service or BrowserAccessService()

    tools = [
        McpTool(
            "self.browser.open_url",
            "Open any website or URL in the Brave browser (or system default).",
            PropertyList([Property("url", PropertyType.STRING)]),
            svc.open_url_payload,
        ),
        McpTool(
            "self.browser.search_amazon",
            "Open browser and search Amazon for products, prices, and reviews.",
            PropertyList([Property("query", PropertyType.STRING)]),
            svc.search_amazon_payload,
        ),
        McpTool(
            "self.browser.search_google",
            "Open browser and search Google for any query.",
            PropertyList([Property("query", PropertyType.STRING)]),
            svc.search_google_payload,
        ),
        McpTool(
            "self.browser.search_youtube",
            "Open browser and search YouTube for videos.",
            PropertyList([Property("query", PropertyType.STRING)]),
            svc.search_youtube_payload,
        ),
        McpTool(
            "self.browser.click",
            "Click on a web page or screen at specific (x, y) coordinates. Set clicks=2 for double-click, button='right' for right-click.",
            PropertyList(
                [
                    Property(
                        "x",
                        PropertyType.INTEGER,
                        default_value=0,
                        min_value=0,
                        max_value=10000,
                    ),
                    Property(
                        "y",
                        PropertyType.INTEGER,
                        default_value=0,
                        min_value=0,
                        max_value=10000,
                    ),
                    Property(
                        "clicks",
                        PropertyType.INTEGER,
                        default_value=1,
                        min_value=1,
                        max_value=3,
                    ),
                    Property(
                        "button", PropertyType.STRING, default_value="left"
                    ),
                ]
            ),
            svc.click_payload,
        ),
        McpTool(
            "self.browser.type_text",
            "Type text or input data into the currently focused element/input field in the browser. Optional press_enter=true to submit.",
            PropertyList(
                [
                    Property("text", PropertyType.STRING),
                    Property(
                        "press_enter",
                        PropertyType.BOOLEAN,
                        default_value=False,
                    ),
                    Property(
                        "clear_first",
                        PropertyType.BOOLEAN,
                        default_value=False,
                    ),
                ]
            ),
            svc.type_text_payload,
        ),
        McpTool(
            "self.browser.press_key",
            "Press a keyboard shortcut or key in the browser (e.g. 'enter', 'tab', 'escape', 'space', 'ctrl+t', 'ctrl+w', 'ctrl+l', 'down', 'up').",
            PropertyList([Property("key", PropertyType.STRING)]),
            svc.press_key_payload,
        ),
        McpTool(
            "self.browser.scroll",
            "Scroll the webpage up or down. Pass direction='down' or 'up', and amount (default 500).",
            PropertyList(
                [
                    Property(
                        "direction", PropertyType.STRING, default_value="down"
                    ),
                    Property(
                        "amount",
                        PropertyType.INTEGER,
                        default_value=500,
                        min_value=100,
                        max_value=5000,
                    ),
                ]
            ),
            svc.scroll_payload,
        ),
        McpTool(
            "self.browser.search_in_browser",
            "Focus the browser address/search bar (Ctrl+L), type the query or URL, and press Enter immediately.",
            PropertyList([Property("query", PropertyType.STRING)]),
            svc.search_in_browser_payload,
        ),
        McpTool(
            "self.browser.get_screen_dimensions",
            "Get screen width, height, and current mouse cursor position for coordinate navigation.",
            PropertyList(),
            svc.get_screen_dimensions_payload,
        ),
        McpTool(
            "self.screen.capture",
            "Capture a screenshot of the current screen to inspect open windows, web pages, and visual UI.",
            PropertyList(),
            svc.capture_screen_payload,
        ),
        McpTool(
            "self.browser.capture_screen",
            "Capture screenshot of the screen to inspect active browser state.",
            PropertyList(),
            svc.capture_screen_payload,
        ),
        McpTool(
            "self.browser.send_whatsapp_message",
            "Open WhatsApp Web in Brave browser and send a message or open chat with a contact.",
            PropertyList(
                [
                    Property(
                        "contact_name_or_phone",
                        PropertyType.STRING,
                        default_value="",
                    ),
                    Property(
                        "message", PropertyType.STRING, default_value=""
                    ),
                ]
            ),
            svc.whatsapp_send_payload,
        ),
        McpTool(
            "self.whatsapp.send_message",
            "Open WhatsApp Web in Brave and send a message or open a chat with a contact or phone number.",
            PropertyList(
                [
                    Property(
                        "contact_name_or_phone",
                        PropertyType.STRING,
                        default_value="",
                    ),
                    Property(
                        "message", PropertyType.STRING, default_value=""
                    ),
                ]
            ),
            svc.whatsapp_send_payload,
        ),
        McpTool(
            "self.whatsapp.open",
            "Open WhatsApp Web directly in Brave browser.",
            PropertyList(),
            svc.whatsapp_open_payload,
        ),
        McpTool(
            "self.browser.open_whatsapp",
            "Open WhatsApp Web in Brave browser.",
            PropertyList(),
            svc.whatsapp_open_payload,
        ),
        McpTool(
            "self.workflow.zip_and_share",
            "Compress a file or folder into a zip archive and open WhatsApp Web in Brave to share it with a contact.",
            PropertyList(
                [
                    Property("source_path", PropertyType.STRING),
                    Property(
                        "contact_name", PropertyType.STRING, default_value=""
                    ),
                    Property("note", PropertyType.STRING, default_value=""),
                ]
            ),
            svc.zip_and_share_workflow_payload,
        ),
    ]

    for tool in tools:
        add_tool(tool)
    logger.info("Registered %d Browser and Workflow MCP tools", len(tools))
