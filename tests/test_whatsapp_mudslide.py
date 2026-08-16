"""Unit tests for Headless Mudslide WhatsApp Service, Neural Voice Note, Screenshot, and ContactMatcher."""

import json
from unittest.mock import MagicMock, patch

from src.mcp.fast_mcp import FastMCP
from src.mcp.tools.whatsapp_mudslide.service import MudslideWhatsAppService
from src.mcp.tools.whatsapp_mudslide.register import register_whatsapp_mudslide_tools
from src.mcp.tools.whatsapp_mudslide.contact_matcher import ContactMatcher


def test_mudslide_service_find_executable():
    svc = MudslideWhatsAppService()
    assert svc.executable is not None


def test_contact_matcher_fuzzy():
    matcher = ContactMatcher()
    matcher.save_contact("Sid", "+917249588412")

    # Exact match
    res_exact = matcher.resolve_contact("Sid")
    assert res_exact["status"] == "resolved"
    assert "7249588412" in res_exact["target"]

    # Fuzzy match ("Sidd" or "Syd")
    res_fuzzy = matcher.resolve_contact("Sidd")
    assert res_fuzzy["status"] == "resolved"
    assert "7249588412" in res_fuzzy["target"]

    # Direct phone digits
    res_digits = matcher.resolve_contact("+919988776655")
    assert res_digits["status"] == "resolved"
    assert "919988776655" in res_digits["target"]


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
        res = json.loads(svc.send_message_payload({"recipient": "Sid", "message": "Hello Sid"}))
        assert res["status"] == "success"
        assert "7249588412" in res["target_phone"]


def test_mudslide_send_screenshot_mock():
    svc = MudslideWhatsAppService()

    with patch("PIL.ImageGrab.grab") as mock_grab:
        mock_img = MagicMock()
        mock_img.mode = "RGB"
        mock_grab.return_value = mock_img
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="Image sent", stderr="")
            res = json.loads(svc.send_screenshot_payload({"recipient": "Sid", "caption": "Check my screen"}))
            assert res["status"] == "success"
            assert res["action"] == "sent_whatsapp_screenshot"


def test_mudslide_send_voice_note_mock():
    svc = MudslideWhatsAppService()

    with patch("edge_tts.Communicate.save") as mock_save:
        with patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="Audio sent", stderr="")
            with patch("os.path.exists", return_value=True):
                with patch("os.path.getsize", return_value=5000):
                    res = json.loads(svc.send_voice_note_payload({
                        "recipient": "Sid",
                        "text": "Hey Sid, this is Ren AI speaking in neural voice!",
                    }))
                    assert res["status"] == "success"
                    assert res["action"] == "sent_whatsapp_voice_note"


def test_mudslide_send_link():
    svc = MudslideWhatsAppService()

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout="Message sent", stderr="")
        res = json.loads(svc.send_link_payload({"recipient": "Sid", "url": "https://github.com/test", "caption": "Check repo"}))
        assert res["status"] == "success"


def test_mudslide_fastmcp_registration():
    fast_mcp = FastMCP()
    register_whatsapp_mudslide_tools(fast_mcp.add_tool_instance)

    assert "self.whatsapp.send" in fast_mcp.tools
    assert "self.whatsapp.send_file" in fast_mcp.tools
    assert "self.whatsapp.send_voice_note" in fast_mcp.tools
    assert "self.whatsapp.send_screenshot" in fast_mcp.tools
    assert "self.whatsapp.send_link" in fast_mcp.tools
    assert "self.whatsapp.status" in fast_mcp.tools
    assert "self.whatsapp.login" in fast_mcp.tools
    assert "self.whatsapp.inbox_summary" in fast_mcp.tools
