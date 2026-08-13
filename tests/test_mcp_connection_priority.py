import json

import pytest

from src.mcp.mcp_server import McpServer


@pytest.mark.asyncio
async def test_ping_succeeds_and_web_gmail_are_on_first_tool_page():
    server = McpServer()
    server.add_common_tools(music_player=object())
    messages = []

    async def send(payload):
        messages.append(json.loads(payload))

    await server.parse_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        send_callback=send,
    )
    first_page = [item["name"] for item in messages[-1]["result"]["tools"]]
    assert "web.search" in first_page
    assert "gmail.search" in first_page
    assert first_page.index("web.search") < first_page.index("self.system.overview")
    assert first_page.index("gmail.search") < first_page.index("self.system.overview")
    assert not any(name.startswith("music_player.") for name in first_page)

    await server.parse_message(
        {"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {}},
        send_callback=send,
    )
    assert messages[-1]["result"] == {}
    server.detach()
