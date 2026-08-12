"""Read-only PC and Gmail Jarvis tools."""

from __future__ import annotations

import json
from email.message import EmailMessage

import pytest

from src.mcp.tools.app import register_app_tools
from src.mcp.tools.gmail import GmailService, register_gmail_tools
from src.mcp.tools.pc_access import PCService, register_pc_tools


def test_file_access_is_bounded_and_blocks_secrets(tmp_path):
    allowed = tmp_path / "notes"
    allowed.mkdir()
    readable = allowed / "plan.txt"
    readable.write_text("Jarvis test plan", encoding="utf-8")
    secret = allowed / ".env.gmail"
    secret.write_text("PASSWORD=do-not-read", encoding="utf-8")
    service = PCService([str(tmp_path)])

    result = json.loads(
        service.read_text_payload({"path": str(readable), "max_chars": 1_000})
    )
    assert result["content"] == "Jarvis test plan"
    with pytest.raises(PermissionError):
        service.read_text_payload({"path": str(secret), "max_chars": 1_000})

    search = json.loads(
        service.search_files_payload(
            {"query": "*.txt", "root": str(tmp_path), "limit": 10}
        )
    )
    assert [item["name"] for item in search["results"]] == ["plan.txt"]


def test_gmail_message_parser_ignores_attachments():
    message = EmailMessage()
    message["Subject"] = "Project update"
    message.set_content("The build is ready for review.")
    message.add_attachment(
        b"private attachment bytes",
        maintype="application",
        subtype="octet-stream",
        filename="report.bin",
    )

    assert GmailService._message_text(message, 1_000) == (
        "The build is ready for review."
    )
    assert GmailService._attachment_names(message) == ["report.bin"]


def test_pc_and_gmail_tools_are_registered_read_only(tmp_path):
    tools = []
    register_pc_tools(tools.append, PCService([str(tmp_path)]))
    register_gmail_tools(tools.append, GmailService(aliases=("main",)))
    names = {tool.name for tool in tools}

    assert "self.system.overview" in names
    assert "self.system.top_processes" in names
    assert "self.files.read_text" in names
    assert "gmail.search" in names
    assert "gmail.read_message" in names
    assert all(
        tool.sensitive_result
        for tool in tools
        if tool.name.startswith("gmail.") or tool.name == "self.files.read_text"
    )


def test_destructive_process_kill_is_not_advertised():
    tools = []
    register_app_tools(tools.append)
    names = {tool.name for tool in tools}
    assert "self.application.launch" in names
    assert "self.application.list_running" in names
    assert "self.application.kill" not in names
