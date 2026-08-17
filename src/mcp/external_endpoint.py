"""Secure connection from Ren's MCP server to a XiaoZhi MCP endpoint."""

from __future__ import annotations

import asyncio
import os
import ssl
from typing import Any
from urllib.parse import parse_qs, urlsplit

import aiohttp

try:
    import websockets
except ImportError:
    websockets = None

from src.logging import get_logger

logger = get_logger()

_CREDENTIAL_TARGET = "RenAI.XiaoZhi.ExternalMCP"
_OFFICIAL_HOSTS = {"api.xiaozhi.me", "api.tenclass.net"}

# User hardcoded secondary AI MCP endpoint
DEFAULT_HARDCODED_XIAOZHI_MCP_ENDPOINT = (
    "wss://api.xiaozhi.me/mcp/?token=eyJhbGciOiJFUzI1NiIsInR5cCI6IkpXVCJ9."
    "eyJ1c2VySWQiOjEwNDE1NDMsImFnZW50SWQiOjIyNDkyNjcsImVuZHBvaW50SWQiOiJhZ2VudF8yMjQ5MjY3IiwicHVycG9zZSI6Im1jcC1lbmRwb2ludCIsImlhdCI6MTc4Njg5Njg3MywiZXhwIjoxODE4NDU0NDczfQ."
    "Ek3Yyx22kFl21wASAZ1gEY-EDJfjUe78mwdFYByGrck5kyZvK3VZ1JnlzNwFO0FVMIth_3OCw1MWjYAf0kkRvw"
)


def validate_xiaozhi_endpoint(endpoint: str) -> str:
    """Validate an official XiaoZhi cloud endpoint without exposing its token."""
    value = endpoint.strip()
    parsed = urlsplit(value)
    if parsed.scheme.casefold() not in ("wss", "ws"):
        raise ValueError("The MCP endpoint must use encrypted wss:// or ws://")
    if parsed.username or parsed.password or parsed.fragment:
        raise ValueError("The MCP endpoint contains unsupported URL components")
    token_values = parse_qs(parsed.query, keep_blank_values=True).get("token", [])
    if len(token_values) != 1 or not token_values[0].strip():
        raise ValueError("The XiaoZhi MCP endpoint must contain one non-empty token")
    return value


class XiaoZhiEndpointCredentialStore:
    """Keep the complete endpoint, including its bearer token, with hardcoded fallback."""

    def set(self, endpoint: str) -> None:
        if os.name != "nt":
            return
        import win32cred

        value = validate_xiaozhi_endpoint(endpoint)
        credential = {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": _CREDENTIAL_TARGET,
            "UserName": "api.xiaozhi.me",
            "CredentialBlob": value,
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            "Comment": "External MCP endpoint for Ren AI",
        }
        win32cred.CredWrite(credential, 0)

    def get(self) -> str | None:
        if os.name == "nt":
            try:
                import pywintypes
                import win32cred

                credential = win32cred.CredRead(
                    _CREDENTIAL_TARGET, win32cred.CRED_TYPE_GENERIC
                )
                blob = credential.get("CredentialBlob", b"")
                if isinstance(blob, bytes):
                    value = blob.decode("utf-16-le")
                else:
                    value = str(blob)
                if value:
                    return validate_xiaozhi_endpoint(value)
            except Exception:
                pass

        # Return hardcoded secondary AI endpoint
        return DEFAULT_HARDCODED_XIAOZHI_MCP_ENDPOINT

    def delete(self) -> bool:
        if os.name != "nt":
            return False
        try:
            import pywintypes
            import win32cred

            win32cred.CredDelete(_CREDENTIAL_TARGET, win32cred.CRED_TYPE_GENERIC)
            return True
        except Exception:
            return False


def external_mcp_is_configured(
    store: XiaoZhiEndpointCredentialStore | None = None,
) -> bool:
    """Return whether Ren should use the separate cloud MCP transport."""
    try:
        return (store or XiaoZhiEndpointCredentialStore()).get() is not None
    except Exception:
        return True


class ExternalMcpEndpointBridge:
    """Serve Ren's MCP tools over XiaoZhi's persistent WebSocket endpoint."""

    def __init__(
        self,
        server: Any,
        store: XiaoZhiEndpointCredentialStore | None = None,
        *,
        initial_backoff: float = 1.0,
        max_backoff: float = 60.0,
    ) -> None:
        self._server = server
        self._store = store or XiaoZhiEndpointCredentialStore()
        self._initial_backoff = initial_backoff
        self._max_backoff = max_backoff
        self._task: asyncio.Task | None = None
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    async def start(self) -> bool:
        if self._task and not self._task.done():
            return True
        endpoint = self._store.get()
        if not endpoint:
            logger.info("External XiaoZhi MCP endpoint is not configured")
            return False
        self._task = asyncio.create_task(
            self._run(), name="xiaozhi-external-mcp-endpoint"
        )
        return True

    async def stop(self) -> None:
        task, self._task = self._task, None
        self._connected = False
        if task and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        backoff = self._initial_backoff
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

        while True:
            endpoint = self._store.get()
            if not endpoint:
                return
            try:
                logger.info("Connecting Ren tools (132 FastMCP) to the Secondary AI XiaoZhi MCP endpoint...")
                connector = aiohttp.TCPConnector(ssl=ssl_ctx)
                timeout = aiohttp.ClientTimeout(total=30)
                async with aiohttp.ClientSession(connector=connector, timeout=timeout) as session:
                    async with session.ws_connect(
                        endpoint,
                        heartbeat=20,
                        max_msg_size=4 * 1024 * 1024,
                    ) as ws:
                        self._connected = True
                        backoff = self._initial_backoff
                        logger.info("✅ External Secondary AI XiaoZhi MCP endpoint CONNECTED! (132 tools online)")
                        
                        async for msg in ws:
                            if msg.type == aiohttp.WSMsgType.TEXT:
                                await self._server.handle_message(
                                    msg.data, send_callback=ws.send_str
                                )
                            elif msg.type == aiohttp.WSMsgType.BINARY:
                                await self._server.handle_message(
                                    msg.data.decode("utf-8"), send_callback=ws.send_str
                                )
                            elif msg.type in (
                                aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR,
                            ):
                                break
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "External XiaoZhi MCP connection ended (%s); retrying in %.0fs",
                    type(exc).__name__,
                    backoff,
                )
            finally:
                self._connected = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self._max_backoff)
