"""Unit tests for Headless Mudslide WhatsApp Service and Tools."""

import json
from unittest.mock import MagicMock, patch

from src.mcp.fast_mcp import FastMCP
from src.mcp.tools.whatsapp_mudslide.service import MudslideWhatsAppService
from src.mcp.tools.whatsapp_mudslide.register import register_whatsapp_mudslide_tools


def test_mudslide_service_find_executable():
    svc = MudslideWhatsAppService()
    assert svc.executable is not None


def test_mudslide_send_message_validation():
    svc = MudslideWhatsAppService()
    res1 = json.loads(svc.send_message_payload({"recipient": "", "message": "hello"}))
    assert res1["status"] == "error"

    res2 = json.loads(svc.send_message_payload({"recipient": "Sid", "message": ""}))
    assert res2["status"] == "error"


def test_mudslide_send_message_mock():
    svc = MudslideWhatsAppService()

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="Message sent", stderr="")
        res = json.loads(svc.send_message_payload({"recipient": "919876543210", "message": "Hello Sid"}))
        assert res["status"] == "success"
        assert res["recipient"] == "919876543210"


def test_mudslide_fastmcp_registration():
    fast_mcp = FastMCP()
    register_whatsapp_mudslide_tools(fast_mcp.add_tool_instance)

    assert "self.whatsapp.send" in fast_mcp.tools
    assert "self.whatsapp.send_file" in fast_mcp.tools
    assert "self.whatsapp.send_voice_note" in fast_mcp.tools
    assert "self.whatsapp.status" in fast_mcp.tools
    assert "self.whatsapp.login" in fast_mcp.tools
