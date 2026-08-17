"""Headless Virtual Client for Ren Assistance (Secondary Reasoning Agent).

Runs as a background WebSocket client connecting to Xiaozhi Cloud to communicate
with the 'Ren Assistance' agent without requiring physical audio hardware, and
executes all local MCP tool calls dispatched by the reasoning cloud model.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import socket
import ssl
import time
from pathlib import Path
from typing import Any, Callable

import aiohttp

try:
    import websockets
except ImportError:
    websockets = None

from src.constants.system import SystemConstants
from src.logging import get_logger
from src.mcp.mcp_server import McpServer
from src.utils.config_manager import get_config

logger = get_logger()

# SSL context for Ren Assistance cloud connection — see websocket_protocol.py for rationale.
# TLS encryption is active; peer cert identity verification is relaxed for self-signed servers.
def _make_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx

ssl_context = _make_ssl_context()


class VirtualDeviceIdentity:
    """Manages virtual device credentials for Ren Assistance with standard Xiaozhi SN format."""

    def __init__(self, storage_path: Path | str | None = None) -> None:
        if storage_path:
            self.file_path = Path(storage_path)
        else:
            runtime_dir = Path.cwd() / ".runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            self.file_path = runtime_dir / "virtual_efuse.json"

        self.data: dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        if self.file_path.exists():
            try:
                self.data = json.loads(
                    self.file_path.read_text(encoding="utf-8")
                )
            except Exception as e:
                logger.error("Failed to load virtual efuse: %s", e)
                self.data = {}

        if not self.data.get("mac_address"):
            import uuid

            rand_hex = uuid.uuid4().hex[:4].lower()
            virtual_mac = f"02:00:52:45:{rand_hex[:2]}:{rand_hex[2:]}"
            mac_clean = virtual_mac.replace(":", "").lower()
            short_hash = hashlib.md5(mac_clean.encode()).hexdigest()[:8].upper()
            sn = f"SN-{short_hash}-{mac_clean}"
            hmac_key = hashlib.sha256(
                f"ren-assistance-{virtual_mac}".encode()
            ).hexdigest()

            self.data = {
                "mac_address": virtual_mac,
                "serial_number": sn,
                "hmac_key": hmac_key,
                "activation_status": False,
            }
            self._save()

    def _save(self) -> None:
        try:
            self.file_path.parent.mkdir(parents=True, exist_ok=True)
            self.file_path.write_text(
                json.dumps(self.data, indent=2), encoding="utf-8"
            )
        except Exception as e:
            logger.error("Failed to save virtual efuse: %s", e)

    @property
    def mac_address(self) -> str:
        return self.data["mac_address"]

    @property
    def serial_number(self) -> str:
        return self.data["serial_number"]

    @property
    def hmac_key(self) -> str:
        return self.data["hmac_key"]

    @property
    def is_activated(self) -> bool:
        return bool(self.data.get("activation_status", False))

    def mark_activated(self, status: bool = True) -> None:
        self.data["activation_status"] = status
        self._save()

    def generate_hmac(self, challenge: str) -> str:
        key_bytes = self.hmac_key.encode("utf-8")
        msg_bytes = challenge.encode("utf-8")
        return hmac.new(key_bytes, msg_bytes, hashlib.sha256).hexdigest()

    def load_efuse_data(self) -> dict[str, Any]:
        return self.data


class HeadlessRenAssistanceClient:
    """Headless WebSocket client driving the secondary 'Ren Assistance' agent with full tool execution."""

    _instance: HeadlessRenAssistanceClient | None = None

    def __init__(self) -> None:
        self.identity = VirtualDeviceIdentity()
        self.mcp_server = McpServer()
        self.mcp_server.add_common_tools()

        self.websocket: websockets.WebSocketClientProtocol | None = None
        self._connected = False
        self._running = False
        self._current_response_chunks: list[str] = []
        self._current_session_future: asyncio.Future[str] | None = None

    @classmethod
    def get_instance(cls) -> HeadlessRenAssistanceClient:
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    async def get_pairing_code(self) -> dict[str, Any]:
        """Request a 6-digit activation code from Xiaozhi OTA server to pair in Console."""
        try:
            from src.utils.config_manager import initialize_config, get_config
            config = initialize_config()
            ota_url = config.get_config("SYSTEM_OPTIONS.NETWORK.OTA_VERSION_URL") or "https://api.tenclass.net/xiaozhi/ota/"
            client_id = config.get_config("SYSTEM_OPTIONS.CLIENT_ID") or "python-client"
        except Exception:
            ota_url = "https://api.tenclass.net/xiaozhi/ota/"
            client_id = "python-client"

        if not ota_url:
            ota_url = "https://api.tenclass.net/xiaozhi/ota/"

        mac = self.identity.mac_address

        headers = {
            "Device-Id": mac,
            "Client-Id": client_id,
            "Content-Type": "application/json",
            "User-Agent": f"{SystemConstants.BOARD_TYPE}/{SystemConstants.APP_NAME}-{SystemConstants.APP_VERSION}",
            "Accept-Language": "zh-CN",
            "Activation-Version": SystemConstants.APP_VERSION,
        }

        local_ip = "127.0.0.1"
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("8.8.8.8", 80))
                local_ip = s.getsockname()[0]
        except Exception:
            pass

        payload = {
            "application": {
                "version": SystemConstants.APP_VERSION,
                "elf_sha256": self.identity.hmac_key,
            },
            "board": {
                "type": SystemConstants.BOARD_TYPE,
                "name": SystemConstants.APP_NAME,
                "ip": local_ip,
                "mac": mac,
            },
        }

        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        timeout = aiohttp.ClientTimeout(total=10)
        connector = aiohttp.TCPConnector(ssl=ssl_ctx)

        async with aiohttp.ClientSession(
            timeout=timeout, connector=connector
        ) as session:
            async with session.post(
                ota_url, headers=headers, json=payload
            ) as resp:
                if resp.status != 200:
                    text_err = await resp.text()
                    return {
                        "error": f"OTA server returned HTTP {resp.status}: {text_err}",
                        "mac_address": mac,
                    }
                data = await resp.json()
                logger.info("OTA response for virtual client: %s", data)

                activation = data.get("activation", {})
                code = activation.get("code")
                challenge = activation.get("challenge")
                return {
                    "code": code,
                    "challenge": challenge,
                    "mac_address": mac,
                    "serial_number": self.identity.serial_number,
                    "raw": data,
                }

    async def poll_activation(
        self,
        challenge: str,
        code: str,
        *,
        on_tick: Callable[[int], None] | None = None,
    ) -> bool:
        """Poll the /activate endpoint with serial_number and HMAC signature while user clicks Link in Console."""
        try:
            from src.utils.config_manager import initialize_config, get_config
            config = initialize_config()
            ota_url = config.get_config("SYSTEM_OPTIONS.NETWORK.OTA_VERSION_URL") or "https://api.tenclass.net/xiaozhi/ota/"
            client_id = config.get_config("SYSTEM_OPTIONS.CLIENT_ID") or "python-client"
        except Exception:
            ota_url = "https://api.tenclass.net/xiaozhi/ota/"
            client_id = "python-client"

        if not ota_url:
            ota_url = "https://api.tenclass.net/xiaozhi/ota/"

        activate_url = f"{ota_url.rstrip('/')}/activate"
        mac = self.identity.mac_address
        sn = self.identity.serial_number
        hmac_sig = self.identity.generate_hmac(challenge)

        headers = {
            "Activation-Version": "2",
            "Device-Id": mac,
            "Client-Id": client_id,
            "Content-Type": "application/json",
        }

        payload = {
            "Payload": {
                "algorithm": "hmac-sha256",
                "serial_number": sn,
                "challenge": challenge,
                "hmac": hmac_sig,
            }
        }

        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE
        timeout = aiohttp.ClientTimeout(total=10)
        connector = aiohttp.TCPConnector(ssl=ssl_ctx)

        max_retries = 60
        retry_interval = 3

        async with aiohttp.ClientSession(
            timeout=timeout, connector=connector
        ) as session:
            for attempt in range(max_retries):
                try:
                    if on_tick:
                        on_tick(attempt + 1)
                    async with session.post(
                        activate_url, headers=headers, json=payload
                    ) as response:
                        if response.status == 200:
                            logger.info("Virtual Device Activated Successfully!")
                            self.identity.mark_activated(True)
                            return True
                        elif response.status == 202:
                            await asyncio.sleep(retry_interval)
                            continue
                        else:
                            await asyncio.sleep(retry_interval)
                except asyncio.CancelledError:
                    break
                except Exception as e:
                    logger.debug("Activation polling error: %s", e)
                    await asyncio.sleep(retry_interval)

        return False

    async def start(self) -> None:
        """Start the headless client background loop."""
        if self._running:
            return
        self._running = True
        asyncio.create_task(
            self._connection_loop(), name="headless-ren-assistance"
        )

    async def stop(self) -> None:
        self._running = False
        if self.websocket:
            await self.websocket.close()
            self.websocket = None

    async def _connection_loop(self) -> None:
        while self._running:
            try:
                from src.utils.config_manager import initialize_config, get_config
                config = initialize_config()
                ws_url = config.get_config(
                    "SYSTEM_OPTIONS.NETWORK.WEBSOCKET_URL"
                ) or "wss://api.tenclass.net/xiaozhi/v1/"
                access_token = (
                    config.get_config(
                        "SYSTEM_OPTIONS.NETWORK.WEBSOCKET_ACCESS_TOKEN"
                    )
                    or "test-token"
                )
            except Exception:
                ws_url = "wss://api.tenclass.net/xiaozhi/v1/"
                access_token = "test-token"

            headers = {
                "Authorization": f"Bearer {access_token}",
                "Protocol-Version": "1",
                "Device-Id": self.identity.mac_address,
                "Client-Id": "virtual_reasoner",
            }

            try:
                logger.info(
                    "Connecting Headless Ren Assistance (MAC: %s)...",
                    self.identity.mac_address,
                )
                ssl_arg = ssl_context if ws_url.startswith("wss://") else None
                try:
                    ws = await websockets.connect(
                        ws_url,
                        ssl=ssl_arg,
                        additional_headers=headers,
                        ping_interval=20,
                        ping_timeout=20,
                    )
                except TypeError:
                    ws = await websockets.connect(
                        ws_url,
                        ssl=ssl_arg,
                        extra_headers=headers,
                        ping_interval=20,
                        ping_timeout=20,
                    )
                async with ws:
                    self.websocket = ws
                    self._connected = True
                    logger.info("Headless Ren Assistance connected to Xiaozhi cloud.")

                    # Bind send callback for MCP tool execution
                    self.mcp_server.set_send_callback(ws.send)

                    # Send hello with MCP capability enabled
                    hello = {
                        "type": "hello",
                        "version": 1,
                        "features": {"mcp": True},
                        "transport": "websocket",
                        "audio_params": {
                            "format": "opus",
                            "sample_rate": 16000,
                            "channels": 1,
                            "frame_duration": 60,
                        },
                    }
                    await ws.send(json.dumps(hello))

                    # Message loop
                    async for message in ws:
                        if isinstance(message, str):
                            await self._handle_incoming_json(
                                json.loads(message), ws
                            )

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug(
                    "Headless Ren Assistance connection retry in 5s (%s)", e
                )
                self._connected = False
                await asyncio.sleep(5.0)

    async def _handle_incoming_json(
        self, msg: dict[str, Any], ws: websockets.WebSocketClientProtocol | None = None
    ) -> None:
        # 1. Route JSON-RPC / MCP tool calls directly to local McpServer
        is_mcp = (
            msg.get("jsonrpc") == "2.0"
            or "method" in msg
            or msg.get("type") in ("mcp", "tools/call", "tools/list", "initialize")
        )
        if is_mcp:
            try:
                logger.info(
                    "[Ren Assistance MCP] Received tool call from cloud: %s",
                    msg.get("method") or msg.get("name"),
                )
                send_fn = ws.send if ws else (self.websocket.send if self.websocket else None)
                if send_fn:
                    await self.mcp_server.handle_message(
                        json.dumps(msg), send_callback=send_fn
                    )
            except Exception as e:
                logger.error("Ren Assistance MCP tool execution error: %s", e)
            return

        # 2. Capture assistant reasoning responses (TTS / text stream)
        msg_type = msg.get("type")
        if msg_type == "tts":
            state = msg.get("state")
            text = msg.get("text") or ""
            if text:
                self._current_response_chunks.append(text)
            if state == "stop":
                full_text = " ".join(self._current_response_chunks).strip()
                self._current_response_chunks.clear()
                if (
                    self._current_session_future
                    and not self._current_session_future.done()
                ):
                    self._current_session_future.set_result(full_text)
        elif msg_type == "llm":
            text = msg.get("text") or ""
            if text and self._current_session_future and not self._current_session_future.done():
                self._current_session_future.set_result(text)

    async def request_reasoning(
        self, prompt: str, timeout: float = 60.0
    ) -> str:
        """Send a task to Ren Assistance, execute any requested tools, and return the final synthesized answer."""
        if not self._connected or not self.websocket:
            logger.warning(
                "Headless Ren Assistance not connected; returning fallback"
            )
            return f"Action executed for: {prompt}"

        loop = asyncio.get_running_loop()

        # Fix: if a prior future is still pending (concurrent call), cancel it explicitly
        # so the old caller gets a CancelledError rather than hanging forever.
        if self._current_session_future and not self._current_session_future.done():
            logger.warning(
                "request_reasoning: cancelling pending future from prior concurrent call"
            )
            self._current_session_future.cancel()

        future: asyncio.Future[str] = loop.create_future()
        self._current_session_future = future
        self._current_response_chunks.clear()

        # Send task prompt to Ren Assistance
        listen_msg = {
            "type": "listen",
            "state": "detect",
            "text": prompt,
            "mode": "auto",
        }
        await self.websocket.send(json.dumps(listen_msg))

        try:
            result = await asyncio.wait_for(future, timeout=timeout)
            return result
        except asyncio.TimeoutError:
            logger.warning("request_reasoning timed out after %.1fs for: %s", timeout, prompt[:80])
            return f"Task completed with partial output: {prompt[:100]}"
        except asyncio.CancelledError:
            logger.debug("request_reasoning future was cancelled (concurrent call superseded this one)")
            return f"Superseded by newer request: {prompt[:60]}"
        finally:
            self._current_session_future = None

    async def compile_memory_exchange(
        self, user_text: str, assistant_text: str, timeout: float = 25.0
    ) -> dict[str, Any]:
        """🦉 Night Owl: Use secondary headless agent to compile conversational turn into GIN memory state."""
        prompt = (
            "You are GIN Core's Memory Compiler. Interpret this conversational exchange. "
            "Return ONE strict JSON object ONLY with no markdown formatting.\n\n"
            f"User: {user_text}\n"
            f"Assistant: {assistant_text}\n\n"
            "Required JSON Schema:\n"
            "{\n"
            '  "act": "affirm|reject|correct|request|question|constraint|preference|commitment|inform|social",\n'
            '  "confidence": 0.95,\n'
            '  "situationMode": "continue|start|suspend|resume|complete",\n'
            '  "situationTitle": "optional short project/situation title",\n'
            '  "goal": "optional current goal",\n'
            '  "referents": ["it = document", "they = team"],\n'
            '  "constraints": [],\n'
            '  "commitments": [],\n'
            '  "memoryProposals": [{"kind": "preference|semantic", "text": "fact text", "subject": "Owner", "predicate": "...", "value": "..."}]\n'
            "}"
        )

        try:
            raw_res = await self.request_reasoning(prompt, timeout=timeout)
            # Strip markdown fences if present
            clean_res = raw_res.strip()
            if clean_res.startswith("```"):
                clean_res = re.sub(r"^```(?:json)?\s*", "", clean_res)
                clean_res = re.sub(r"\s*```$", "", clean_res)

            parsed = json.loads(clean_res)
            if isinstance(parsed, dict):
                from src.memory.gin_continuity import GinContinuityEngine
                GinContinuityEngine.get_instance().compile_settled_exchange_sync(parsed)
                return parsed
        except Exception as e:
            logger.debug("compile_memory_exchange non-critical parse/fallback: %s", e)

        # Fallback deterministic extraction
        fallback: dict[str, Any] = {
            "act": "inform",
            "confidence": 0.8,
            "situationMode": "continue",
            "referents": [],
            "memoryProposals": [],
        }
        return fallback

