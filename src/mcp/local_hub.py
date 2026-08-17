"""Local PC Central MCP Hub Server.

Provides a lightweight, bidirectional WebSocket/JSON-RPC server running on the user's PC.
Connects with local applications, tools, and the Xiaozhi (Saoshi) console.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

import websockets

try:
    from websockets.asyncio.server import ServerConnection as WebSocketServerConnection
except ImportError:
    try:
        from websockets.server import WebSocketServerProtocol as WebSocketServerConnection
    except ImportError:
        WebSocketServerConnection = Any  # type: ignore

from src.logging import get_logger
from src.mcp.mcp_server import McpServer

logger = get_logger()

DEFAULT_HUB_HOST = "127.0.0.1"
DEFAULT_HUB_PORT = 8765


class LocalMcpHub:
    """Central Local MCP Hub orchestrating PC tools, browser automation, and console bridging."""

    def __init__(
        self,
        host: str = DEFAULT_HUB_HOST,
        port: int = DEFAULT_HUB_PORT,
        mcp_server: McpServer | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.server_instance: websockets.WebSocketServer | None = None
        self.mcp = mcp_server or McpServer()
        self._active_clients: set[WebSocketServerConnection] = set()
        self._running = False

        # Initialize tools
        self.mcp.add_common_tools()

    async def start(self) -> None:
        """Start the local MCP Hub WebSocket server."""
        if self._running:
            return

        self._running = True
        logger.info(
            "Starting Local Central MCP Hub on ws://%s:%d ...", self.host, self.port
        )
        self.server_instance = await websockets.serve(
            self._handle_client,
            self.host,
            self.port,
            ping_interval=20,
            ping_timeout=20,
        )
        logger.info(
            "Local Central MCP Hub active on ws://%s:%d (%d tools registered)",
            self.host,
            self.port,
            len(self.mcp.tools),
        )

    async def stop(self) -> None:
        """Stop the local MCP Hub server."""
        self._running = False
        if self._active_clients:
            close_tasks = [client.close() for client in self._active_clients]
            await asyncio.gather(*close_tasks, return_exceptions=True)
            self._active_clients.clear()

        if self.server_instance:
            self.server_instance.close()
            await self.server_instance.wait_closed()
            self.server_instance = None
        logger.info("Local Central MCP Hub stopped.")

    async def _handle_client(self, websocket: WebSocketServerConnection) -> None:
        """Handle individual WebSocket client connections."""
        self._active_clients.add(websocket)
        client_addr = websocket.remote_address
        logger.info("Client connected to Local MCP Hub: %s", client_addr)

        async def send_response(payload: dict[str, Any] | str) -> None:
            if not websocket.closed:
                text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
                await websocket.send(text)

        try:
            async for message in websocket:
                try:
                    if isinstance(message, bytes):
                        message = message.decode("utf-8")
                    data = json.loads(message)
                    logger.debug("Hub received message: %s", data)

                    response = await self.mcp.parse_message(
                        data, send_callback=send_response
                    )
                    if response is not None:
                        text = response if isinstance(response, str) else json.dumps(response, ensure_ascii=False)
                        await websocket.send(text)
                except json.JSONDecodeError:
                    await websocket.send(
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "error": {
                                    "code": -32700,
                                    "message": "Parse error",
                                },
                                "id": None,
                            }
                        )
                    )
                except Exception as exc:
                    logger.error("Error processing hub message: %s", exc, exc_info=True)
                    await websocket.send(
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "error": {
                                    "code": -32603,
                                    "message": f"Internal error: {exc}",
                                },
                                "id": None,
                            }
                        )
                    )
        except websockets.exceptions.ConnectionClosed:
            logger.info("Client disconnected from Local MCP Hub: %s", client_addr)
        finally:
            self._active_clients.discard(websocket)

    def get_status(self) -> dict[str, Any]:
        """Get the current operational status of the Hub."""
        return {
            "running": self._running,
            "host": self.host,
            "port": self.port,
            "connected_clients": len(self._active_clients),
            "tool_count": len(self.mcp.tools),
            "tools": [t.name for t in self.mcp.tools],
        }


async def main() -> None:
    """Standalone runner for the Local Central MCP Hub."""
    hub = LocalMcpHub(host=DEFAULT_HUB_HOST, port=DEFAULT_HUB_PORT)
    await hub.start()
    print(
        f"==> Local Central MCP Hub running on ws://{DEFAULT_HUB_HOST}:{DEFAULT_HUB_PORT}"
    )
    print(f"==> {len(hub.mcp.tools)} tools loaded. Press Ctrl+C to terminate.")
    try:
        while True:
            await asyncio.sleep(1)
    except (KeyboardInterrupt, asyncio.CancelledError):
        await hub.stop()


if __name__ == "__main__":
    asyncio.run(main())
