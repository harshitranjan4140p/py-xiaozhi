"""Unit tests for Browser Search (Amazon, Google, YouTube), FastMCP tools, and Autonomous Research."""

import asyncio
import json
from unittest.mock import MagicMock, patch

from src.mcp.autonomous_task_runner import AutonomousTaskRunner
from src.mcp.fast_mcp import FastMCP
from src.mcp.tools.browser_access.register import register_browser_tools
from src.mcp.tools.browser_access.service import BrowserAccessService


def test_browser_search_payloads():
    svc = BrowserAccessService()

    with patch.object(svc, "open_url_payload", return_value=json.dumps({"status": "success"})) as mock_open:
        # Amazon search
        res_amz = svc.search_amazon_payload({"query": "mechanical keyboard"})
        mock_open.assert_called_with({"url": "https://www.amazon.com/s?k=mechanical%20keyboard"})

        # Google search
        res_goog = svc.search_google_payload({"query": "fastmcp python"})
        mock_open.assert_called_with({"url": "https://www.google.com/search?q=fastmcp%20python"})

        # YouTube search
        res_yt = svc.search_youtube_payload({"query": "lofi hip hop"})
        mock_open.assert_called_with({"url": "https://www.youtube.com/results?search_query=lofi%20hip%20hop"})


def test_browser_fastmcp_tool_registration():
    fast_mcp = FastMCP()
    register_browser_tools(fast_mcp.add_tool_instance)

    assert "self.browser.open_url" in fast_mcp.tools
    assert "self.browser.search_amazon" in fast_mcp.tools
    assert "self.browser.search_google" in fast_mcp.tools
    assert "self.browser.search_youtube" in fast_mcp.tools


def test_autonomous_task_runner_amazon_and_research():
    runner = AutonomousTaskRunner()

    # 1. Amazon execution
    with patch("src.mcp.tools.browser_access.service.BrowserAccessService.search_amazon_payload", return_value=json.dumps({"status": "success"})):
        res_amz = asyncio.run(runner.execute_task("search amazon for wireless earbuds", "amazon"))
        assert "Amazon search for 'wireless earbuds'" in res_amz

    # 2. Google execution
    with patch("src.mcp.tools.browser_access.service.BrowserAccessService.search_google_payload", return_value=json.dumps({"status": "success"})):
        res_goog = asyncio.run(runner.execute_task("search google for best laptops 2026", "general"))
        assert "Google search for 'best laptops 2026'" in res_goog

    # 3. Web research execution
    mock_search_results = json.dumps({
        "results": [
            {"title": "AI Agents in 2026", "content": "Autonomous agents perform continuous scheduling and triage.", "url": "https://example.com/ai"}
        ]
    })
    from unittest.mock import AsyncMock
    with patch("src.mcp.tools.web_access.service.search_web", new=AsyncMock(return_value=mock_search_results)):
        res_res = asyncio.run(runner.execute_task("do research on autonomous AI agents", "research"))
        assert "AI Agents in 2026" in res_res


def test_no_accidental_whatsapp_dispatch():
    runner = AutonomousTaskRunner()

    # 1. Non-explicit command mentioning "message" MUST NOT trigger WhatsApp
    with patch("src.mcp.tools.whatsapp_mudslide.service.MudslideWhatsAppService.send_message_payload") as mock_send:
        res = asyncio.run(runner.execute_task("Did I get any new message?", "general"))
        mock_send.assert_not_called()
        assert "Completed research" in res or "Task processed" in res

    # 2. WhatsApp without contact name MUST NOT send to Sid
    with patch("src.mcp.tools.whatsapp_mudslide.service.MudslideWhatsAppService.send_message_payload") as mock_send:
        res_no_contact = asyncio.run(runner.execute_task("Send a WhatsApp message saying test", "whatsapp"))
        mock_send.assert_not_called()
        assert "No recipient contact was specified" in res_no_contact
