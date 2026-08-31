from __future__ import annotations

import asyncio
import email
import imaplib
import json
import re
import smtplib
from datetime import UTC, datetime
from email.header import decode_header, make_header
from email.message import EmailMessage, Message
from email.policy import default as default_policy
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .models import GmailConfiguration, SignalCreate, SignalSeverity, WhatsAppConfiguration
from .proactive import ProactiveIntelligenceService
from .security import read_protected_json, write_protected_json


class IntegrationSecretStore:
    """DPAPI-protected local connector settings and cursors."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = asyncio.Lock()
        self._data: dict[str, Any] = {"gmail": {}, "whatsapp": {}}
        self.load_error = ""

    async def initialize(self) -> None:
        async with self._lock:
            if self.path.exists():
                try:
                    raw = json.loads(read_protected_json(self.path))
                    if isinstance(raw, dict):
                        self._data.update(raw)
                        return
                except Exception as exc:
                    self.load_error = str(exc)
            self._write()

    async def get(self, connector: str) -> dict[str, Any]:
        async with self._lock:
            return dict(self._data.get(connector) or {})

    async def update(self, connector: str, updates: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            current = dict(self._data.get(connector) or {})
            current.update(updates)
            current["updated_at"] = datetime.now(UTC).isoformat()
            self._data[connector] = current
            self.load_error = ""
            self._write()
            return dict(current)

    async def clear(self, connector: str) -> None:
        async with self._lock:
            self._data[connector] = {}
            self._write()

    def _write(self) -> None:
        write_protected_json(
            self.path,
            json.dumps(self._data, ensure_ascii=False, separators=(",", ":")),
        )


class GmailImapConnector:
    IMAP_HOST = "imap.gmail.com"
    SMTP_HOST = "smtp.gmail.com"

    def __init__(self, store: IntegrationSecretStore, proactive: ProactiveIntelligenceService) -> None:
        self.store = store
        self.proactive = proactive
        self._worker: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._stopping = False
        self._last_error = ""
        self._last_poll_at = ""

    async def start(self) -> None:
        if self._worker is not None and not self._worker.done():
            return
        self._stopping = False
        self._worker = asyncio.create_task(self._loop(), name="ren-gmail-imap")
        self._wake.set()

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None

    async def configure(self, create: GmailConfiguration) -> dict[str, Any]:
        if "@" not in create.email or "\n" in create.email or "\r" in create.email:
            raise ValueError("Enter a valid Gmail address")
        password = re.sub(r"\s+", "", create.app_password)
        configured = {
            "email": create.email.strip(),
            "app_password": password,
            "enabled": create.enabled,
            "poll_seconds": create.poll_seconds,
            "last_uid": 0,
            "unread_bootstrap": create.initial_sync == "unread",
        }
        test = await asyncio.to_thread(self._test_sync, configured)
        if create.initial_sync == "latest":
            configured["last_uid"] = int(test.get("latest_uid") or 0)
        await self.store.update("gmail", configured)
        self._last_error = ""
        self._wake.set()
        return await self.status()

    async def disconnect(self) -> None:
        await self.store.clear("gmail")
        self._last_error = ""
        self._wake.set()

    async def test(self) -> dict[str, Any]:
        config = await self.store.get("gmail")
        self._require_config(config)
        result = await asyncio.to_thread(self._test_sync, config)
        self._last_error = ""
        return {"ok": True, "email": config["email"], **result}

    async def status(self) -> dict[str, Any]:
        config = await self.store.get("gmail")
        return {
            "configured": bool(config.get("email") and config.get("app_password")),
            "enabled": bool(config.get("enabled")),
            "email": str(config.get("email") or ""),
            "poll_seconds": int(config.get("poll_seconds") or 60),
            "last_uid": int(config.get("last_uid") or 0),
            "last_poll_at": self._last_poll_at,
            "last_error": self._last_error,
            "authentication": "Google app password over TLS IMAP/SMTP",
            "auto_reply": False,
            "credentials": "local-windows-user-protected",
        }

    async def send(self, recipient: str, subject: str, body: str) -> dict[str, Any]:
        if not recipient.strip() or any(char in recipient for char in "\r\n"):
            raise ValueError("Recipient is required")
        if len(subject) > 998 or len(body) > 200_000:
            raise ValueError("Message is too large")
        config = await self.store.get("gmail")
        self._require_config(config)
        await asyncio.to_thread(self._send_sync, config, recipient.strip(), subject, body)
        return {
            "ok": True,
            "sent": True,
            "from": config["email"],
            "to": recipient.strip(),
            "subject": subject,
        }

    async def poll_now(self) -> dict[str, Any]:
        count = await self._poll_once()
        return {"ok": True, "new_messages": count, "status": await self.status()}

    async def _loop(self) -> None:
        while not self._stopping:
            config = await self.store.get("gmail")
            if config.get("enabled") and config.get("email") and config.get("app_password"):
                try:
                    await self._poll_once()
                    self._last_error = ""
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._last_error = str(exc)[:500]
            delay = max(30, min(int(config.get("poll_seconds") or 60), 3600))
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def _poll_once(self) -> int:
        config = await self.store.get("gmail")
        self._require_config(config)
        messages, latest_uid = await asyncio.to_thread(self._poll_sync, config)
        for item in messages:
            sender_address = self._address(item["from"])
            await self.proactive.ingest(
                SignalCreate(
                    source="gmail",
                    kind="new-message",
                    severity=SignalSeverity.INFO,
                    title=f"Email from {item['from']}: {item['subject']}",
                    summary=item["preview"],
                    evidence={
                        "uid": item["uid"],
                        "message_id": item["message_id"],
                        "date": item["date"],
                        "reply_requires_explicit_send": True,
                    },
                    entity_keys=[sender_address, sender_address.partition("@")[2]],
                    dedup_key=f"gmail:{config['email'].casefold()}:{item['uid']}",
                )
            )
        if latest_uid > int(config.get("last_uid") or 0):
            await self.store.update("gmail", {"last_uid": latest_uid})
        self._last_poll_at = datetime.now(UTC).isoformat()
        return len(messages)

    @classmethod
    def _test_sync(cls, config: dict[str, Any]) -> dict[str, Any]:
        with imaplib.IMAP4_SSL(cls.IMAP_HOST, 993, timeout=20) as client:
            client.login(config["email"], config["app_password"])
            client.select("INBOX", readonly=True)
            status, data = client.uid("search", None, "ALL")
            if status != "OK":
                raise RuntimeError("Gmail IMAP search failed")
            ids = data[0].split() if data and data[0] else []
            return {"latest_uid": int(ids[-1]) if ids else 0}

    @classmethod
    def _poll_sync(cls, config: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
        last_uid = max(0, int(config.get("last_uid") or 0))
        with imaplib.IMAP4_SSL(cls.IMAP_HOST, 993, timeout=25) as client:
            client.login(config["email"], config["app_password"])
            client.select("INBOX", readonly=True)
            unread_bootstrap = bool(config.get("unread_bootstrap")) and last_uid == 0
            criteria = "UNSEEN" if unread_bootstrap else f"UID {last_uid + 1}:*"
            status, data = client.uid("search", None, criteria)
            if status != "OK":
                raise RuntimeError("Gmail IMAP search failed")
            ids = [int(value) for value in (data[0].split() if data and data[0] else [])]
            ids = [value for value in ids if value > last_uid][-25:]
            results = []
            for uid in ids:
                status, fetched = client.uid("fetch", str(uid), "(BODY.PEEK[])")
                if status != "OK" or not fetched:
                    continue
                raw = next((part[1] for part in fetched if isinstance(part, tuple)), None)
                if not isinstance(raw, bytes):
                    continue
                message = email.message_from_bytes(raw, policy=default_policy)
                results.append(
                    {
                        "uid": uid,
                        "from": cls._header(message.get("From")),
                        "subject": cls._header(message.get("Subject")) or "(no subject)",
                        "date": cls._header(message.get("Date")),
                        "message_id": cls._header(message.get("Message-ID")),
                        "preview": cls._plain_text(message)[:2000],
                    }
                )
            latest_uid = max(ids, default=last_uid)
            if unread_bootstrap:
                all_status, all_data = client.uid("search", None, "ALL")
                if all_status == "OK" and all_data and all_data[0]:
                    latest_uid = int(all_data[0].split()[-1])
            return results, latest_uid

    @classmethod
    def _send_sync(
        cls, config: dict[str, Any], recipient: str, subject: str, body: str
    ) -> None:
        message = EmailMessage()
        message["From"] = config["email"]
        message["To"] = recipient
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP_SSL(cls.SMTP_HOST, 465, timeout=25) as client:
            client.login(config["email"], config["app_password"])
            client.send_message(message)

    @staticmethod
    def _header(value: Any) -> str:
        if not value:
            return ""
        try:
            return str(make_header(decode_header(str(value))))[:1000]
        except Exception:
            return str(value)[:1000]

    @staticmethod
    def _plain_text(message: Message) -> str:
        if message.is_multipart():
            parts = []
            for part in message.walk():
                if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition", "")).casefold():
                    try:
                        parts.append(str(part.get_content()))
                    except Exception:
                        continue
            return "\n".join(parts).strip()
        try:
            return str(message.get_content()).strip()
        except Exception:
            return ""

    @staticmethod
    def _address(value: str) -> str:
        match = re.search(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+", value, flags=re.IGNORECASE)
        return match.group(0).casefold() if match else value.casefold()[:160]

    @staticmethod
    def _require_config(config: dict[str, Any]) -> None:
        if not config.get("email") or not config.get("app_password"):
            raise RuntimeError("Gmail is not configured")


class WhatsAppConnector:
    def __init__(self, store: IntegrationSecretStore, proactive: ProactiveIntelligenceService) -> None:
        self.store = store
        self.proactive = proactive
        self._client = httpx.AsyncClient(timeout=15, follow_redirects=False)
        self._worker: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._stopping = False
        self._last_error = ""
        self._last_event_id = 0
        self._last_poll_at = ""

    async def start(self) -> None:
        if self._worker is not None and not self._worker.done():
            return
        self._stopping = False
        self._worker = asyncio.create_task(self._loop(), name="ren-whatsapp-connector")
        self._wake.set()

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._worker is not None:
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)
            self._worker = None

    async def close(self) -> None:
        await self.stop()
        await self._client.aclose()

    async def configure(self, create: WhatsAppConfiguration) -> dict[str, Any]:
        base_url = self._validate_base_url(create.base_url)
        await self.store.update(
            "whatsapp",
            {
                "base_url": base_url,
                "token": create.token,
                "enabled": create.enabled,
                "poll_seconds": create.poll_seconds,
            },
        )
        self._last_error = ""
        self._last_event_id = 0
        self._wake.set()
        return await self.status()

    async def disconnect(self) -> None:
        await self.store.clear("whatsapp")
        self._last_error = ""
        self._last_event_id = 0
        self._wake.set()

    async def status(self) -> dict[str, Any]:
        config = await self.store.get("whatsapp")
        base = {
            "configured": bool(config.get("base_url") and config.get("token")),
            "enabled": bool(config.get("enabled")),
            "base_url": str(config.get("base_url") or "http://127.0.0.1:8771"),
            "pairing_url": f"{str(config.get('base_url') or 'http://127.0.0.1:8771').rstrip('/')}/pair",
            "last_event_id": self._last_event_id,
            "last_poll_at": self._last_poll_at,
            "last_error": self._last_error,
            "unofficial": True,
            "auto_reply": False,
            "session_storage": "isolated-sidecar-volume",
        }
        if not base["configured"]:
            return base
        try:
            response = await self._request("GET", "/health")
            base["sidecar"] = response
        except Exception as exc:
            base["sidecar"] = {"ok": False, "error": str(exc)}
        return base

    async def send(self, recipient: str, text: str) -> dict[str, Any]:
        if not recipient.strip() or not text.strip():
            raise ValueError("Recipient and text are required")
        if len(text) > 20_000:
            raise ValueError("Message is too large")
        return await self._request(
            "POST", "/send", json_body={"to": recipient.strip(), "text": text}
        )

    async def poll_now(self) -> dict[str, Any]:
        count = await self._poll_once()
        return {"ok": True, "new_messages": count, "status": await self.status()}

    async def _loop(self) -> None:
        while not self._stopping:
            config = await self.store.get("whatsapp")
            if config.get("enabled") and config.get("base_url") and config.get("token"):
                try:
                    await self._poll_once()
                    self._last_error = ""
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    self._last_error = str(exc)[:500]
            delay = max(2, min(int(config.get("poll_seconds") or 3), 300))
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except TimeoutError:
                pass

    async def _poll_once(self) -> int:
        payload = await self._request("GET", f"/events?after={self._last_event_id}")
        items = payload.get("events") or []
        count = 0
        for item in items:
            self._last_event_id = max(self._last_event_id, int(item.get("event_id") or 0))
            if item.get("type") != "message" or item.get("from_me"):
                continue
            sender = str(item.get("from") or "")[:200]
            message_id = str(item.get("message_id") or "")[:300]
            text = str(item.get("text") or "")[:4000]
            await self.proactive.ingest(
                SignalCreate(
                    source="whatsapp",
                    kind="new-message",
                    severity=SignalSeverity.INFO,
                    title=f"WhatsApp message from {sender}",
                    summary=text,
                    evidence={
                        "message_id": message_id,
                        "timestamp": item.get("timestamp"),
                        "reply_requires_explicit_send": True,
                    },
                    entity_keys=[sender],
                    dedup_key=f"whatsapp:{message_id}",
                )
            )
            count += 1
        self._last_poll_at = datetime.now(UTC).isoformat()
        return count

    async def _request(
        self, method: str, path: str, *, json_body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        config = await self.store.get("whatsapp")
        if not config.get("base_url") or not config.get("token"):
            raise RuntimeError("WhatsApp connector is not configured")
        response = await self._client.request(
            method,
            f"{str(config['base_url']).rstrip('/')}{path}",
            headers={"Authorization": f"Bearer {config['token']}"},
            json=json_body,
        )
        response.raise_for_status()
        value = response.json()
        if not isinstance(value, dict):
            raise RuntimeError("WhatsApp sidecar returned an invalid response")
        return value

    @staticmethod
    def _validate_base_url(value: str) -> str:
        parsed = urlparse(value.strip())
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("WhatsApp sidecar must use a loopback-only http URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("WhatsApp sidecar URL contains unsupported components")
        return value.rstrip("/")


class IntegrationManager:
    def __init__(self, data_dir: Path, proactive: ProactiveIntelligenceService) -> None:
        self.store = IntegrationSecretStore(data_dir / "integration-secrets.dat")
        self.gmail = GmailImapConnector(self.store, proactive)
        self.whatsapp = WhatsAppConnector(self.store, proactive)

    async def start(self) -> None:
        await self.store.initialize()
        await asyncio.gather(self.gmail.start(), self.whatsapp.start())

    async def stop(self) -> None:
        await asyncio.gather(self.gmail.stop(), self.whatsapp.stop())

    async def close(self) -> None:
        await asyncio.gather(self.gmail.stop(), self.whatsapp.close())

    async def status(self) -> dict[str, Any]:
        gmail, whatsapp = await asyncio.gather(self.gmail.status(), self.whatsapp.status())
        return {
            "gmail": gmail,
            "whatsapp": whatsapp,
            "load_error": self.store.load_error,
        }
