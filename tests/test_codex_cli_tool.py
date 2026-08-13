from __future__ import annotations

import asyncio
import json


def test_codex_cli_tool_is_registered():
    from src.mcp.mcp_server import McpServer

    server = McpServer()
    server.add_common_tools()
    tool = next(item for item in server.tools if item.name == "codex.inspect_project")
    assert tool.sensitive_result is True


def test_codex_cli_is_read_only_and_bounded(monkeypatch):
    from src.mcp.tools.codex_cli.service import CodexCliService

    observed = {}

    class Process:
        returncode = 0

        async def communicate(self, prompt):
            observed["prompt"] = prompt.decode()
            return b"Safe answer", b"ignored"

    async def create(*command, **kwargs):
        observed["command"] = command
        return Process()

    monkeypatch.setattr("src.mcp.tools.codex_cli.service.shutil.which", lambda _: "codex.cmd")
    monkeypatch.setattr("src.mcp.tools.codex_cli.service.asyncio.create_subprocess_exec", create)

    result = asyncio.run(CodexCliService().inspect_project({"request": "Explain MCP"}))
    payload = json.loads(result)
    assert payload["mode"] == "read-only"
    assert payload["answer"] == "Safe answer"
    assert "--sandbox" in observed["command"]
    assert "read-only" in observed["command"]
    assert "--ephemeral" in observed["command"]
    assert "Explain MCP" in observed["prompt"]
