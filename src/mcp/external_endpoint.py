"""Secure connection from Ren's MCP server to a XiaoZhi MCP endpoint."""

from __future__ import annotations

import asyncio
import os
from typing import Any
from urllib.parse import parse_qs, urlsplit

import websockets

from src.logging import get_logger

logger = get_logger()

_CREDENTIAL_TARGET = "RenAI.XiaoZhi.ExternalMCP"
_OFFICIAL_HOSTS = {"api.xiaozhi.me"}


def validate_xiaozhi_endpoint(endpoint: str) -> str:
    """Validate an official XiaoZhi cloud endpoint without exposing its token."""
    value = endpoint.strip()
    parsed = urlsplit(value)
    if parsed.scheme.casefold() != "wss":
        raise ValueError("The MCP endpoint must use encrypted wss://")
    if parsed.username or parsed.password or parsed.fragment:
        raise ValueError("The MCP endpoint contains unsupported URL components")
    if (parsed.hostname or "").casefold() not in _OFFICIAL_HOSTS:
        raise ValueError("Only the official api.xiaozhi.me MCP endpoint is accepted")
    if parsed.path.rstrip("/") != "/mcp":
        raise ValueError("The XiaoZhi MCP endpoint path must be /mcp/")
    token_values = parse_qs(parsed.query, keep_blank_values=True).get("token", [])
    if len(token_values) != 1 or not token_values[0].strip():
        raise ValueError("The XiaoZhi MCP endpoint must contain one non-empty token")
    return value


class XiaoZhiEndpointCredentialStore:
    """Keep the complete endpoint, including its bearer token, in the OS vault."""

    def set(self, endpoint: str) -> None:
        if os.name != "nt":
            raise RuntimeError("Secure XiaoZhi endpoint storage currently requires Windows")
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
        if os.name != "nt":
            return None
        import pywintypes
        import win32cred

        try:
            credential = win32cred.CredRead(
                _CREDENTIAL_TARGET, win32cred.CRED_TYPE_GENERIC
            )
        except pywintypes.error:
            return None
        blob = credential.get("CredentialBlob", b"")
        if isinstance(blob, bytes):
            value = blob.decode("utf-16-le")
        else:
            value = str(blob)
        try:
            return validate_xiaozhi_endpoint(value)
        except ValueError:
            logger.error("The stored XiaoZhi MCP endpoint is invalid; connection disabled")
            return None

    def delete(self) -> bool:
        if os.name != "nt":
            return False
        import pywintypes
        import win32cred

        try:
            win32cred.CredDelete(_CREDENTIAL_TARGET, win32cred.CRED_TYPE_GENERIC)
            return True
        except pywintypes.error:
            return False


def external_mcp_is_configured(
    store: XiaoZhiEndpointCredentialStore | None = None,
) -> bool:
    """Return whether Ren should use the separate cloud MCP transport."""
    try:
        return (store or XiaoZhiEndpointCredentialStore()).get() is not None
    except Exception:
        return False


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
        if not self._store.get():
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
        while True:
            endpoint = self._store.get()
            if not endpoint:
                return
            try:
                logger.info("Connecting Ren tools to the XiaoZhi MCP endpoint")
                async with websockets.connect(
                    endpoint,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=5,
                    max_size=2 * 1024 * 1024,
                ) as websocket:
                    self._connected = True
                    backoff = self._initial_backoff
                    logger.info("External XiaoZhi MCP endpoint connected")
                    async for message in websocket:
                        if isinstance(message, bytes):
                            message = message.decode("utf-8")
                        await self._server.parse_message(
                            message, send_callback=websocket.send
                        )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Never log the exception text: WebSocket exceptions may include
                # the credential-bearing endpoint URL.
                logger.warning(
                    "External XiaoZhi MCP connection ended (%s); retrying in %.0fs",
                    type(exc).__name__,
                    backoff,
                )
            finally:
                self._connected = False
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self._max_backoff)
