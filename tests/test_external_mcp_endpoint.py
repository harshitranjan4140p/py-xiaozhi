from __future__ import annotations

import asyncio
import json

import pytest


def test_validate_official_xiaozhi_endpoint():
    from src.mcp.external_endpoint import validate_xiaozhi_endpoint

    endpoint = "wss://api.xiaozhi.me/mcp/?token=secret"
    assert validate_xiaozhi_endpoint(endpoint) == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "ws://api.xiaozhi.me/mcp/?token=secret",
        "wss://example.com/mcp/?token=secret",
        "wss://api.xiaozhi.me/other/?token=secret",
        "wss://api.xiaozhi.me/mcp/",
        "wss://user:pass@api.xiaozhi.me/mcp/?token=secret",
    ],
)
def test_validate_rejects_unsafe_xiaozhi_endpoints(endpoint):
    from src.mcp.external_endpoint import validate_xiaozhi_endpoint

    with pytest.raises(ValueError):
        validate_xiaozhi_endpoint(endpoint)


def test_mcp_request_callback_is_scoped_to_transport():
    from src.mcp.mcp_server import McpServer

    async def scenario():
        server = McpServer()
        embedded: list[dict] = []
        external: list[dict] = []

        async def embedded_send(payload):
            embedded.append(json.loads(payload))

        async def external_send(payload):
            external.append(json.loads(payload))

        server.set_send_callback(embedded_send)
        request = {"jsonrpc": "2.0", "id": 7, "method": "tools/list", "params": {}}
        await server.parse_message(request, send_callback=external_send)
        await server.parse_message({**request, "id": 8})
        assert [item["id"] for item in external] == [7]
        assert [item["id"] for item in embedded] == [8]

    asyncio.run(scenario())


def test_external_bridge_routes_raw_websocket_messages(monkeypatch):
    from src.mcp.external_endpoint import ExternalMcpEndpointBridge

    class Store:
        def get(self):
            return "wss://api.xiaozhi.me/mcp/?token=hidden"

    class Server:
        def __init__(self):
            self.calls = []

        async def parse_message(self, message, send_callback=None):
            self.calls.append((message, send_callback))

    class Socket:
        def __init__(self):
            self.sent = []

        async def send(self, value):
            self.sent.append(value)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if hasattr(self, "done"):
                raise asyncio.CancelledError
            self.done = True
            return '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'

    socket = Socket()

    class ConnectContext:
        async def __aenter__(self):
            return socket

        async def __aexit__(self, *_):
            return False

    monkeypatch.setattr(
        "src.mcp.external_endpoint.websockets.connect", lambda *a, **k: ConnectContext()
    )

    async def scenario():
        server = Server()
        bridge = ExternalMcpEndpointBridge(server, Store())
        task = asyncio.create_task(bridge._run())
        while not server.calls:
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert server.calls[0][0].startswith('{"jsonrpc"')
        assert server.calls[0][1] == socket.send

    asyncio.run(scenario())
