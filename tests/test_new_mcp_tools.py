"""Test suite for newly integrated Ren Assistance MCP tools.

Verifies registration, schemas, and execution of:
- Browser-use
- OmniParser
- Windows Computer Use
- Mem0 Memory
- LightRAG
- External MCP Bridge
"""

import json
import pytest
from src.mcp.mcp_server import McpServer
from src.mcp.tools.browser_use import BrowserUseService, register_browser_use_tools
from src.mcp.tools.omniparser import OmniParserService, register_omniparser_tools
from src.mcp.tools.windows_computer_use import WindowsComputerUseService, register_computer_use_tools
from src.mcp.tools.mem0_memory import Mem0MemoryService, register_mem0_tools
from src.mcp.tools.lightrag import LightRAGService, register_lightrag_tools
from src.mcp.tools.external_mcp_bridge import ExternalMcpBridgeService, register_external_mcp_tools


def test_mcp_server_common_tools_registration():
    """Verify all 6 tool suites are successfully registered in McpServer."""
    server = McpServer()
    server.add_common_tools()
    tool_names = [t.name for t in server.tools]

    # Verify browser-use
    assert "self.browser_use.run_task" in tool_names
    assert "self.browser_use.extract_page_content" in tool_names

    # Verify omniparser
    assert "self.omniparser.parse_screen" in tool_names
    assert "self.omniparser.click_element" in tool_names

    # Verify windows computer use
    assert "self.computer_use.click" in tool_names
    assert "self.computer_use.type_text" in tool_names
    assert "self.computer_use.hotkey" in tool_names
    assert "self.computer_use.scroll" in tool_names
    assert "self.computer_use.active_window_info" in tool_names

    # Verify mem0
    assert "self.mem0.add_memory" in tool_names
    assert "self.mem0.search_memories" in tool_names
    assert "self.mem0.get_all_memories" in tool_names

    # Verify lightrag
    assert "self.lightrag.index_document" in tool_names
    assert "self.lightrag.query" in tool_names
    assert "self.lightrag.list_indexed_docs" in tool_names

    # Verify external mcp bridge
    assert "self.mcp_hub.list_servers" in tool_names
    assert "self.mcp_hub.register_server" in tool_names
    assert "self.mcp_hub.call_tool" in tool_names


@pytest.mark.asyncio
async def test_windows_computer_use_service():
    svc = WindowsComputerUseService()
    info_res = await svc.active_window_info_payload()
    data = json.loads(info_res)
    assert data.get("status") == "success"
    assert "screen_resolution" in data


@pytest.mark.asyncio
async def test_mem0_memory_service(tmp_path):
    svc = Mem0MemoryService()
    add_res = await svc.add_memory_payload({"content": "User prefers dark mode and Python 3.11", "user_id": "test_user"})
    data = json.loads(add_res)
    assert data.get("status") == "success"

    search_res = await svc.search_memories_payload({"query": "dark mode", "user_id": "test_user"})
    sdata = json.loads(search_res)
    assert sdata.get("status") == "success"


@pytest.mark.asyncio
async def test_lightrag_service(tmp_path):
    svc = LightRAGService(storage_dir=tmp_path)
    index_res = await svc.index_document_payload(
        {"file_path_or_text": "Ren AI is a multi-modal desktop assistant with voice and MCP tools.", "doc_name": "ren_intro.md"}
    )
    idata = json.loads(index_res)
    assert idata.get("status") == "success"

    query_res = await svc.query_payload({"query": "multi-modal voice"})
    qdata = json.loads(query_res)
    assert qdata.get("status") == "success"
    assert qdata.get("total_matched_documents") >= 1


@pytest.mark.asyncio
async def test_external_mcp_bridge_service():
    svc = ExternalMcpBridgeService()
    list_res = await svc.list_servers_payload()
    ldata = json.loads(list_res)
    assert ldata.get("status") == "success"
    assert "filesystem" in ldata.get("servers", {})


@pytest.mark.asyncio
async def test_omniparser_service():
    svc = OmniParserService()
    parse_res = await svc.parse_screen_payload()
    pdata = json.loads(parse_res)
    assert pdata.get("status") == "success"
    assert "interactive_elements" in pdata
