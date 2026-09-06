from __future__ import annotations

import asyncio
import secrets
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx

from .config import TelegramSettings
from .database import Database
from .events import EventHub


TelegramInboundHandler = Callable[[str], Awaitable[None]]


class TelegramService:
    """Small, dependency-free Telegram Bot API notification bridge.

    The bot token never enters config.toml, the database, logs, events, or model
    context. The first chat must prove possession of a locally generated pairing
    code before Ren stores its numeric chat identifier.
    """

    def __init__(
        self,
        database: Database,
        events: EventHub,
        settings: TelegramSettings,
        data_dir: Path,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.db = database
        self.events = events
        self.settings = settings
        self.data_dir = data_dir
        self.token_path = self._resolve_path(
            settings.token_file, data_dir / "secrets" / "telegram_bot_token.txt"
        )
        self.chat_id_path = self._resolve_path(
            settings.chat_id_file, data_dir / "telegram" / "chat_id.txt"
        )
        self.pairing_code_path = data_dir / "telegram" / "pairing_code.txt"
        self.offset_path = data_dir / "telegram" / "update_offset.txt"
        self._client = client or httpx.AsyncClient(timeout=35.0)
        self._owns_client = client is None
        self._worker_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._wake = asyncio.Event()
        self._inbound_handler: TelegramInboundHandler | None = None

    @staticmethod
    def _resolve_path(configured: str, fallback: Path) -> Path:
        return Path(configured).expanduser().resolve() if configured.strip() else fallback

    def set_inbound_handler(self, handler: TelegramInboundHandler) -> None:
        self._inbound_handler = handler

    async def start(self) -> None:
        if not self.settings.enabled:
            return
        if self._worker_task is not None and not self._worker_task.done():
            return
        self._stopping = False
        self._ensure_pairing_code()
        self._worker_task = asyncio.create_task(
            self._poll_loop(), name="ren-telegram"
        )

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._worker_task is not None:
            self._worker_task.cancel()
            await asyncio.gather(self._worker_task, return_exceptions=True)
            self._worker_task = None

    async def close(self) -> None:
        await self.stop()
        if self._owns_client:
            await self._client.aclose()

    async def status(self) -> dict[str, Any]:
        return {
            "enabled": self.settings.enabled,
            "configured": bool(self._read_token()),
            "paired": self._read_chat_id() is not None,
            "running": bool(self._worker_task and not self._worker_task.done()),
            "pairing_required": self._read_chat_id() is None,
            "setup": (
                "Run configure-telegram.bat, then send the displayed /start code "
                "to your Telegram bot."
            ),
        }

    async def send_message(self, text: str) -> bool:
        token = self._read_token()
        chat_id = self._read_chat_id()
        message = text.strip()
        if not self.settings.enabled or not token or chat_id is None or not message:
            return False
        payload = {"chat_id": chat_id, "text": message[:4096]}
        try:
            result = await self._api(token, "sendMessage", payload)
            ok = bool(result.get("ok"))
            await self.db.audit(
                "telegram",
                "telegram.message_sent" if ok else "telegram.message_failed",
                str(chat_id),
                {"characters": len(payload["text"])},
            )
            return ok
        except Exception as exc:
            await self.db.audit(
                "telegram",
                "telegram.message_failed",
                str(chat_id),
                {"error": type(exc).__name__},
            )
            return False

    async def _poll_loop(self) -> None:
        backoff = 2.0
        while not self._stopping:
            token = self._read_token()
            if not self.settings.enabled or not token:
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=5.0)
                except TimeoutError:
                    pass
                self._wake.clear()
                continue
            try:
                offset = self._read_offset()
                result = await self._api(
                    token,
                    "getUpdates",
                    {
                        "offset": offset,
                        "timeout": self.settings.poll_timeout_seconds,
                        "allowed_updates": ["message"],
                    },
                )
                for update in result.get("result", []):
                    await self._handle_update(token, update)
                    self._write_offset(int(update.get("update_id", 0)) + 1)
                backoff = 2.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self.db.audit(
                    "telegram",
                    "telegram.poll_failed",
                    "bot-api",
                    {"error": type(exc).__name__},
                )
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=backoff)
                except TimeoutError:
                    pass
                self._wake.clear()
                backoff = min(backoff * 2, 60.0)

    async def _handle_update(self, token: str, update: dict[str, Any]) -> None:
        message = update.get("message") or {}
        chat = message.get("chat") or {}
        sender = message.get("from") or {}
        chat_id = chat.get("id")
        text = str(message.get("text") or "").strip()
        if chat_id is None or not text:
            return
        paired_chat = self._read_chat_id()
        if paired_chat is None:
            expected = self._ensure_pairing_code()
            supplied = text.removeprefix("/start").strip()
            if text.startswith("/start") and secrets.compare_digest(supplied, expected):
                self._write_private(self.chat_id_path, str(int(chat_id)))
                self.pairing_code_path.unlink(missing_ok=True)
                await self._api(
                    token,
                    "sendMessage",
                    {"chat_id": chat_id, "text": "Ren Telegram is paired and online."},
                )
                await self.db.audit(
                    "telegram",
                    "telegram.paired",
                    str(chat_id),
                    {"user_id": sender.get("id")},
                )
            return
        if int(chat_id) != paired_chat:
            return
        if text.casefold() in {"/status", "/ping"}:
            await self._api(
                token,
                "sendMessage",
                {"chat_id": chat_id, "text": "Ren is online and listening quietly."},
            )
            return
        if self.settings.forward_messages_to_presence and self._inbound_handler is not None:
            await self._inbound_handler(text[:4000])
            await self.events.broadcast(
                {
                    "type": "telegram.message",
                    "payload": {"direction": "inbound", "characters": len(text[:4000])},
                }
            )

    async def _api(
        self, token: str, method: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        response = await self._client.post(
            f"https://api.telegram.org/bot{token}/{method}", json=payload
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or not data.get("ok"):
            raise RuntimeError(f"Telegram Bot API rejected {method}")
        return data

    def _read_token(self) -> str:
        try:
            return self.token_path.read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def _read_chat_id(self) -> int | None:
        try:
            return int(self.chat_id_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return None

    def _read_offset(self) -> int:
        try:
            return max(0, int(self.offset_path.read_text(encoding="utf-8").strip()))
        except (OSError, ValueError):
            return 0

    def _write_offset(self, value: int) -> None:
        self._write_private(self.offset_path, str(max(0, value)))

    def _ensure_pairing_code(self) -> str:
        try:
            existing = self.pairing_code_path.read_text(encoding="utf-8").strip()
        except OSError:
            existing = ""
        if existing:
            return existing
        code = secrets.token_hex(4).upper()
        self._write_private(self.pairing_code_path, code)
        return code

    @staticmethod
    def _write_private(path: Path, value: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(value, encoding="utf-8")
        temporary.replace(path)
