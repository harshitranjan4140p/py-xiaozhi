"""Test suite for FastMCP engine and McpServer integration."""

import json
import pytest
from src.mcp.fast_mcp import FastMCP
from src.mcp.mcp_server import McpServer


@pytest.mark.asyncio
async def test_fast_mcp_decorator_and_schema():
    mcp = FastMCP("TestMCP", "1.0.0")

    @mcp.tool(name="calculate_sum", description="Calculates the sum of two integers.")
    def add(a: int, b: int = 10) -> int:
        return a + b

    assert "calculate_sum" in mcp.tools
    tool = mcp.tools["calculate_sum"]
    assert tool.description == "Calculates the sum of two integers."

    schema = tool.to_json()["inputSchema"]
    assert schema["type"] == "object"
    assert "a" in schema["properties"]
    assert schema["properties"]["a"]["type"] == "integer"
    assert "b" in schema["properties"]
    assert schema["properties"]["b"]["default"] == 10
    assert schema["required"] == ["a"]


@pytest.mark.asyncio
async def test_fast_mcp_json_rpc_dispatch():
    mcp = FastMCP("TestEngine", "2.0.0")

    @mcp.tool()
    async def greet(name: str) -> str:
        """Greets a user by name."""
        return f"Hello, {name}!"

    responses = []

    def mock_send(msg: str):
        responses.append(json.loads(msg))

    # 1. Test initialize
    init_req = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    await mcp.handle_message(init_req, send_callback=mock_send)
    assert len(responses) == 1
    assert responses[0]["id"] == 1
    assert responses[0]["result"]["serverInfo"]["name"] == "TestEngine"

    # 2. Test tools/list
    list_req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    await mcp.handle_message(list_req, send_callback=mock_send)
    assert len(responses) == 2
    assert responses[1]["id"] == 2
    tool_names = [t["name"] for t in responses[1]["result"]["tools"]]
    assert "greet" in tool_names

    # 3. Test tools/call
    call_req = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "greet", "arguments": {"name": "Ren"}},
    }
    await mcp.handle_message(call_req, send_callback=mock_send)
    assert len(responses) == 3
    assert responses[2]["id"] == 3
    assert "Hello, Ren!" in str(responses[2]["result"])


@pytest.mark.asyncio
async def test_mcp_server_fast_mcp_bridge():
    server = McpServer()
    server.add_common_tools()

    responses = []

    def mock_send(msg: str):
        responses.append(json.loads(msg))

    # Test tools/list on full server
    list_req = {"jsonrpc": "2.0", "id": 100, "method": "tools/list", "params": {}}
    await server.handle_message(list_req, send_callback=mock_send)

    assert len(responses) == 1
    tools = responses[0]["result"]["tools"]
    tool_names = [t["name"] for t in tools]

    # Verify presence of all primary tools
    assert "self.browser.open_url" in tool_names
    assert "self.browser_use.run_task" in tool_names
    assert "self.computer_use.click" in tool_names
    assert "self.mem0.add_memory" in tool_names
    assert "self.lightrag.query" in tool_names
    assert "self.mcp_hub.list_servers" in tool_names
