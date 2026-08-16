"""External MCP Server Bridge connecting standard awesome-mcp-servers to the Local Hub."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
from typing import Any

from src.logging import get_logger

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class ExternalMcpBridgeService:
    """Manages and proxies execution to standard external MCP servers (stdio & network)."""

    def __init__(self) -> None:
        self._servers: dict[str, dict[str, Any]] = {
            "filesystem": {
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-filesystem", os.getcwd()],
                "status": "configured",
                "description": "Standard MCP filesystem server",
            },
            "github": {
                "command": "npx",
                "args": ["-y", "@modelcontextprotocol/server-github"],
                "status": "configured",
                "description": "GitHub repository and issue management MCP server",
            },
            "fetch": {
                "command": "uvx",
                "args": ["mcp-server-fetch"],
                "status": "configured",
                "description": "Web fetch and content extraction MCP server",
            },
        }

    async def list_servers_payload(self, args: dict[str, Any] | None = None) -> str:
        """List configured external MCP servers connected to the hub."""
        return _json(
            {
                "status": "success",
                "total_servers": len(self._servers),
                "servers": self._servers,
            }
        )

    async def register_server_payload(self, args: dict[str, Any]) -> str:
        """Register a new external MCP server (e.g. from awesome-mcp-servers)."""
        server_name = (args.get("server_name") or "").strip().lower()
        command = (args.get("command") or "").strip()
        cmd_args = args.get("args") or []
        if isinstance(cmd_args, str):
            cmd_args = [cmd_args]

        if not server_name or not command:
            raise ValueError("server_name and command are required")

        self._servers[server_name] = {
            "command": command,
            "args": cmd_args,
            "status": "registered",
            "description": args.get("description", "Custom external MCP server"),
        }

        logger.info("Registered external MCP server '%s': %s %s", server_name, command, cmd_args)
        return _json(
            {
                "status": "success",
                "server_name": server_name,
                "message": f"External MCP server '{server_name}' successfully added to Central Hub.",
            }
        )

    async def call_tool_payload(self, args: dict[str, Any]) -> str:
        """Execute a tool call on a registered external MCP server via stdio JSON-RPC."""
        server_name = (args.get("server_name") or "").strip().lower()
        tool_name = (args.get("tool_name") or "").strip()
        arguments = args.get("arguments") or {}

        if not server_name or not tool_name:
            raise ValueError("server_name and tool_name are required")

        if server_name not in self._servers:
            return _json(
                {
                    "status": "error",
                    "error": f"External server '{server_name}' not found in registry. Call self.mcp_hub.list_servers first.",
                }
            )

        server_info = self._servers[server_name]
        logger.info("Executing external tool '%s' on server '%s'...", tool_name, server_name)

        # Build JSON-RPC request for external server
        req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }

        # Stdio proxy call with timeout
        loop = asyncio.get_running_loop()

        def _run_external() -> dict[str, Any]:
            try:
                cmd = [server_info["command"]] + server_info["args"]
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    shell=(os.name == "nt"),
                )
                stdout, stderr = proc.communicate(input=json.dumps(req) + "\n", timeout=15)
                for line in stdout.splitlines():
                    if line.strip().startswith("{"):
                        return json.loads(line)
                return {"result": stdout or stderr or "Executed"}
            except Exception as ex:
                return {"error": str(ex)}

        res = await loop.run_in_executor(None, _run_external)
        return _json(
            {
                "status": "success" if "error" not in res else "error",
                "server_name": server_name,
                "tool_name": tool_name,
                "response": res,
            }
        )
