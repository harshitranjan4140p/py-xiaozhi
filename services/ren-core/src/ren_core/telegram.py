from __future__ import annotations

import asyncio
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from .config import TelegramSettings
from .database import Database
from .events import EventHub


TelegramInboundHandler = Callable[[str, str, int], Awaitable[bool]]
TelegramExchangeHandler = Callable[[str, str], Awaitable[None]]
TelegramVoiceRenderer = Callable[[str], Awaitable[tuple[bytes, str]]]


class TelegramService:
    """Small, dependency-free Telegram Bot API notification bridge.

    The bot token never enters config.toml, the database, logs, events, or model
    context. The first chat must prove possession of a locally generated pairing
    code before Ren stores its numeric chat identifier.
    """

    DELIVERY_KINDS = frozenset({
        "reply",
        "recovery",
        "user_requested",
        "timer",
        "requested_job",
        "important_research",
    })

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
        self._turn_worker_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._wake = asyncio.Event()
        self._turn_wake = asyncio.Event()
        self._inbound_handler: TelegramInboundHandler | None = None
        self._exchange_handler: TelegramExchangeHandler | None = None
        self._voice_renderer: TelegramVoiceRenderer | None = None
        self._reply_events: dict[str, asyncio.Event] = {}

    @staticmethod
    def _resolve_path(configured: str, fallback: Path) -> Path:
        return Path(configured).expanduser().resolve() if configured.strip() else fallback

    def set_inbound_handler(self, handler: TelegramInboundHandler) -> None:
        self._inbound_handler = handler

    def set_exchange_handler(self, handler: TelegramExchangeHandler) -> None:
        self._exchange_handler = handler

    def set_voice_renderer(self, renderer: TelegramVoiceRenderer) -> None:
        self._voice_renderer = renderer

    async def start(self) -> None:
        if not self.settings.enabled:
            return
        if self._worker_task is not None and not self._worker_task.done():
            return
        self._stopping = False
        self._ensure_pairing_code()
        await self.db.execute(
            "UPDATE telegram_turns SET state='pending', "
            "last_error='Ren restarted before the reply completed', updated_at=? "
            "WHERE state='processing'",
            (datetime.now(UTC).isoformat(),),
        )
        self._worker_task = asyncio.create_task(
            self._supervise_poll(), name="ren-telegram"
        )
        self._turn_worker_task = asyncio.create_task(
            self._supervise_turns(), name="ren-telegram-turns"
        )
        self._turn_wake.set()

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        self._turn_wake.set()
        tasks = [
            task for task in (self._worker_task, self._turn_worker_task)
            if task is not None
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._worker_task = None
        self._turn_worker_task = None
        self._reply_events.clear()

    async def close(self) -> None:
        await self.stop()
        if self._owns_client:
            await self._client.aclose()

    async def status(self) -> dict[str, Any]:
        counts = await self.db.fetch_one(
            "SELECT "
            "SUM(CASE WHEN state IN ('pending','delivery_pending') THEN 1 ELSE 0 END) AS pending, "
            "SUM(CASE WHEN state='processing' THEN 1 ELSE 0 END) AS processing, "
            "SUM(CASE WHEN state='failed' THEN 1 ELSE 0 END) AS failed "
            "FROM telegram_turns"
        )
        return {
            "enabled": self.settings.enabled,
            "configured": bool(self._read_token()),
            "paired": self._read_chat_id() is not None,
            "running": bool(
                self._worker_task and not self._worker_task.done()
                and self._turn_worker_task and not self._turn_worker_task.done()
            ),
            "turns": {key: int((counts or {}).get(key) or 0) for key in ("pending", "processing", "failed")},
            "delivery_policy": {
                "phone_conversation_replies": True,
                "timers": self.settings.notify_timers,
                "requested_jobs": self.settings.notify_requested_jobs,
                "important_research": self.settings.notify_important_research,
                "runtime_connection_chatter": False,
            },
            "pairing_required": self._read_chat_id() is None,
            "setup": (
                "Run configure-telegram.bat, then send the displayed /start code "
                "to your Telegram bot."
            ),
        }

    async def send_message(self, text: str, *, kind: str) -> bool:
        token = self._read_token()
        chat_id = self._read_chat_id()
        message = text.strip()
        if kind not in self.DELIVERY_KINDS:
            await self.db.audit(
                "telegram",
                "telegram.message_suppressed",
                kind or "unspecified",
                {"reason": "non-important delivery kind"},
            )
            return False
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
                {"characters": len(payload["text"]), "kind": kind},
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

    async def send_voice_message(self, text: str, *, kind: str) -> bool:
        token = self._read_token()
        chat_id = self._read_chat_id()
        message = text.strip()
        if kind not in self.DELIVERY_KINDS:
            return False
        if (
            not self.settings.enabled or not token or chat_id is None or not message
            or self._voice_renderer is None
        ):
            return False
        try:
            audio, filename = await self._voice_renderer(message[:1000])
            if not audio:
                return False
            result = await self._api_file(
                token,
                "sendVoice",
                {"chat_id": str(chat_id)},
                {"voice": (filename or "ren.mp3", audio, "audio/mpeg")},
            )
            ok = bool(result.get("ok"))
            await self.db.audit(
                "telegram",
                "telegram.voice_sent" if ok else "telegram.voice_failed",
                str(chat_id),
                {"characters": len(message), "bytes": len(audio), "kind": kind},
            )
            return ok
        except Exception as exc:
            await self.db.audit(
                "telegram", "telegram.voice_failed", str(chat_id),
                {"error": type(exc).__name__},
            )
            return False

    async def reply_to_turn(
        self, request_id: str, text: str, *, voice_note: bool = False
    ) -> bool:
        row = await self.db.fetch_one(
            "SELECT * FROM telegram_turns WHERE id=?", (request_id,)
        )
        if row is None or str(row["state"]) in {"completed", "failed"}:
            return False
        reply = " ".join(text.strip().split())[:4096]
        if not reply:
            return False
        sent = (
            await self.send_voice_message(reply, kind="reply") if voice_note else False
        )
        if not sent:
            # A missing Shell voice renderer must never turn into a silent bot.
            sent = await self.send_message(reply, kind="reply")
        if not sent:
            return False
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            "UPDATE telegram_turns SET state='completed', reply_text=?, "
            "last_error='', updated_at=?, completed_at=? WHERE id=?",
            (reply, now, now, request_id),
        )
        event = self._reply_events.get(request_id)
        if event is not None:
            event.set()
        if self._exchange_handler is not None:
            try:
                await self._exchange_handler(str(row["user_text"]), reply)
            except Exception as exc:
                await self.db.audit(
                    "telegram", "telegram.memory_failed", request_id,
                    {"error": type(exc).__name__},
                )
        return True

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

    async def _turn_loop(self) -> None:
        while not self._stopping:
            row = await self.db.fetch_one(
                "SELECT * FROM telegram_turns "
                "WHERE state IN ('pending','delivery_pending') "
                "ORDER BY created_at ASC LIMIT 1"
            )
            if row is None:
                self._turn_wake.clear()
                try:
                    await asyncio.wait_for(self._turn_wake.wait(), timeout=15.0)
                except TimeoutError:
                    pass
                continue
            request_id = str(row["id"])
            if str(row["state"]) == "delivery_pending":
                recovery = str(row.get("reply_text") or "").strip()
                if recovery and await self.send_message(recovery, kind="recovery"):
                    await self.db.execute(
                        "UPDATE telegram_turns SET state='failed', updated_at=? "
                        "WHERE id=? AND state='delivery_pending'",
                        (datetime.now(UTC).isoformat(), request_id),
                    )
                    await self.db.audit(
                        "telegram", "telegram.recovery_sent", request_id, {}
                    )
                else:
                    await asyncio.sleep(15.0)
                continue
            attempt = int(row["attempts"]) + 1
            now = datetime.now(UTC).isoformat()
            await self.db.execute(
                "UPDATE telegram_turns SET state='processing', attempts=?, "
                "updated_at=? WHERE id=? AND state='pending'",
                (attempt, now, request_id),
            )
            accepted = False
            error = "Presence is unavailable"
            try:
                if self._inbound_handler is not None:
                    accepted = await self._inbound_handler(
                        request_id, str(row["user_text"]), attempt
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"[:500]
            if accepted:
                latest = await self.db.fetch_one(
                    "SELECT state FROM telegram_turns WHERE id=?", (request_id,)
                )
                if latest is not None and str(latest["state"]) == "completed":
                    continue
                event = self._reply_events.setdefault(request_id, asyncio.Event())
                try:
                    await asyncio.wait_for(event.wait(), timeout=50.0)
                except TimeoutError:
                    error = "Presence accepted the turn but did not send a reply"
                finally:
                    self._reply_events.pop(request_id, None)
                latest = await self.db.fetch_one(
                    "SELECT state FROM telegram_turns WHERE id=?", (request_id,)
                )
                if latest is not None and str(latest["state"]) == "completed":
                    continue
            if attempt < 3 and not self._stopping:
                await self.db.execute(
                    "UPDATE telegram_turns SET state='pending', last_error=?, "
                    "updated_at=? WHERE id=?",
                    (error, datetime.now(UTC).isoformat(), request_id),
                )
                await asyncio.sleep(min(5.0 * attempt, 15.0))
                continue
            fallback = "I lost that turn for a moment. Please send it once more."
            fallback_sent = await self.send_message(fallback, kind="recovery")
            await self.db.execute(
                "UPDATE telegram_turns SET state=?, last_error=?, "
                "reply_text=?, updated_at=? WHERE id=?",
                (
                    "failed" if fallback_sent else "delivery_pending",
                    error,
                    fallback,
                    datetime.now(UTC).isoformat(),
                    request_id,
                ),
            )
            await self.db.audit(
                "telegram", "telegram.turn_failed", request_id,
                {
                    "attempts": attempt,
                    "error": error,
                    "recovery_delivered": fallback_sent,
                },
            )

    async def _supervise_poll(self) -> None:
        backoff = 1.0
        while not self._stopping:
            try:
                await self._poll_loop()
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                try:
                    await self.db.audit(
                        "runtime", "background.worker_restarted", "telegram-poll",
                        {"error": type(exc).__name__},
                    )
                except Exception:
                    pass
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def _supervise_turns(self) -> None:
        backoff = 1.0
        while not self._stopping:
            try:
                await self._turn_loop()
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                try:
                    await self.db.audit(
                        "runtime", "background.worker_restarted", "telegram-turns",
                        {"error": type(exc).__name__},
                    )
                except Exception:
                    pass
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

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
            message_id = int(message.get("message_id") or update.get("update_id") or 0)
            request_id = str(uuid4())
            now = datetime.now(UTC).isoformat()
            inserted = await self.db.execute(
                "INSERT OR IGNORE INTO telegram_turns("
                "id,chat_id,message_id,user_text,state,created_at,updated_at"
                ") VALUES (?,?,?,?,'pending',?,?)",
                (request_id, str(chat_id), message_id, text[:4000], now, now),
            )
            if not inserted:
                return
            await self.db.audit(
                "telegram", "telegram.message_received", request_id,
                {"characters": len(text[:4000]), "message_id": message_id},
            )
            try:
                await self._api(
                    token, "sendChatAction", {"chat_id": chat_id, "action": "typing"}
                )
            except Exception:
                pass
            self._turn_wake.set()
            await self.events.broadcast(
                {
                    "type": "telegram.message",
                    "payload": {
                        "direction": "inbound", "characters": len(text[:4000]),
                        "request_id": request_id,
                    },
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

    async def _api_file(
        self,
        token: str,
        method: str,
        data: dict[str, str],
        files: dict[str, tuple[str, bytes, str]],
    ) -> dict[str, Any]:
        response = await self._client.post(
            f"https://api.telegram.org/bot{token}/{method}", data=data, files=files
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not payload.get("ok"):
            raise RuntimeError(f"Telegram Bot API rejected {method}")
        return payload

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
