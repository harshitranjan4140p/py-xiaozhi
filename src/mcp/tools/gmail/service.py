"""Secure, bounded, read-only Gmail access over IMAP TLS."""

from __future__ import annotations

import email
import imaplib
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.header import decode_header
from email.message import Message
from html import unescape
from typing import Any

_TARGET_PREFIX = "RenAI.Gmail."


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class WindowsCredentialStore:
    """Stores Gmail app passwords in Windows Credential Manager, not config files."""

    @staticmethod
    def target(alias: str) -> str:
        normalized = re.sub(r"[^a-z0-9_-]", "", alias.casefold())
        if not normalized:
            raise ValueError("Invalid Gmail account alias")
        return f"{_TARGET_PREFIX}{normalized}"

    def set(self, alias: str, email_address: str, app_password: str) -> None:
        if os.name != "nt":
            raise RuntimeError("The secure Gmail migration currently requires Windows")
        import win32cred

        password = "".join(app_password.split())
        if "@" not in email_address or not password:
            raise ValueError("A Gmail address and app password are required")
        credential = {
            "Type": win32cred.CRED_TYPE_GENERIC,
            "TargetName": self.target(alias),
            "UserName": email_address.strip(),
            "CredentialBlob": password,
            "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
            "Comment": "Read-only Gmail IMAP credential for Ren AI",
        }
        win32cred.CredWrite(credential, 0)

    def get(self, alias: str) -> tuple[str, str] | None:
        if os.name != "nt":
            return None
        import win32cred

        try:
            credential = win32cred.CredRead(
                self.target(alias), win32cred.CRED_TYPE_GENERIC
            )
        except win32cred.error:
            return None
        blob = credential.get("CredentialBlob", b"")
        if isinstance(blob, bytes):
            password = blob.decode("utf-16-le")
        else:
            password = str(blob)
        username = str(credential.get("UserName") or "").strip()
        return (username, "".join(password.split())) if username and password else None


class GmailService:
    """Queries Gmail without modifying message state or exposing credentials."""

    def __init__(
        self,
        aliases: tuple[str, ...] = ("main", "school"),
        store: WindowsCredentialStore | None = None,
    ) -> None:
        self.aliases = tuple(alias.casefold() for alias in aliases)
        self.store = store or WindowsCredentialStore()

    def accounts_payload(self, _args: dict[str, Any]) -> str:
        accounts = []
        for alias in self.aliases:
            credential = self.store.get(alias)
            accounts.append(
                {
                    "alias": alias,
                    "configured": credential is not None,
                    "address": self._mask_email(credential[0]) if credential else None,
                    "access": "read-only IMAP over TLS",
                }
            )
        return _json({"accounts": accounts, "can_send": False, "can_delete": False})

    def search_payload(self, args: dict[str, Any]) -> str:
        account = (args.get("account") or "all").casefold().strip()
        query = (args.get("query") or "").strip()
        unread_only = bool(args.get("unread_only", False))
        since_days = max(0, min(int(args.get("since_days", 0)), 365))
        limit = max(1, min(int(args.get("limit", 5)), 10))
        aliases = self._select_aliases(account)

        messages: list[dict[str, Any]] = []
        errors: list[str] = []
        with ThreadPoolExecutor(max_workers=len(aliases)) as executor:
            futures = {
                executor.submit(
                    self._search_account,
                    alias,
                    query,
                    unread_only,
                    since_days,
                    limit,
                ): alias
                for alias in aliases
            }
            for future in as_completed(futures):
                alias = futures[future]
                try:
                    messages.extend(future.result())
                except Exception as exc:
                    errors.append(f"{alias}: {self._safe_error(exc)}")

        messages.sort(key=lambda row: row.get("date", ""), reverse=True)
        return _json(
            {
                "query": query,
                "messages": messages[:limit],
                "errors": errors,
                "read_only": True,
            }
        )

    def read_message_payload(self, args: dict[str, Any]) -> str:
        alias = (args.get("account") or "").casefold().strip()
        if alias not in self.aliases:
            raise ValueError(f"account must be one of: {', '.join(self.aliases)}")
        uid = re.sub(r"[^0-9]", "", str(args.get("uid") or ""))
        if not uid:
            raise ValueError("A numeric message UID from gmail.search is required")

        client = self._connect(alias)
        try:
            status, data = client.uid("fetch", uid, "(BODY.PEEK[])")
            if status != "OK":
                raise RuntimeError("Gmail did not return that message")
            raw = self._fetch_bytes(data)
            if not raw:
                raise RuntimeError("The message could not be decoded")
            message = email.message_from_bytes(raw)
            return _json(
                {
                    "account": alias,
                    "uid": uid,
                    "from": self._decode(message.get("From", "")),
                    "to": self._decode(message.get("To", "")),
                    "date": self._decode(message.get("Date", "")),
                    "subject": self._decode(message.get("Subject", "")) or "(no subject)",
                    "body": self._message_text(message, 16_000),
                    "attachments": self._attachment_names(message),
                    "read_only": True,
                }
            )
        except imaplib.IMAP4.error as exc:
            raise RuntimeError(f"Gmail read failed for account {alias}") from exc
        finally:
            self._close(client)

    def test_connections(self) -> dict[str, bool]:
        results = {}
        for alias in self.aliases:
            try:
                client = self._connect(alias)
                results[alias] = True
                self._close(client)
            except Exception:
                results[alias] = False
        return results

    def latest_uids(self) -> dict[str, int]:
        """Return each configured inbox's newest UID without changing mail state."""
        result: dict[str, int] = {}
        for alias in self.aliases:
            client = self._connect(alias)
            try:
                status, data = client.uid("search", None, "ALL")
                if status != "OK":
                    raise RuntimeError(f"Gmail UID baseline failed for account {alias}")
                uids = [int(value) for value in (data[0] or b"").split() if value.isdigit()]
                result[alias] = max(uids, default=0)
            finally:
                self._close(client)
        return result

    def new_messages_since(
        self, alias: str, last_uid: int, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Fetch bounded previews for messages newer than ``last_uid``.

        This uses BODY.PEEK and opens INBOX read-only, so it never marks mail as
        read. Only a small leading body section is fetched; attachments are not.
        """
        if alias not in self.aliases:
            raise ValueError(f"account must be one of: {', '.join(self.aliases)}")
        last_uid = max(0, int(last_uid))
        limit = max(1, min(int(limit), 50))
        client = self._connect(alias)
        try:
            status, data = client.uid("search", None, "ALL")
            if status != "OK":
                raise RuntimeError(f"Gmail new-mail search failed for account {alias}")
            new_uids = sorted(
                int(value)
                for value in (data[0] or b"").split()
                if value.isdigit() and int(value) > last_uid
            )[:limit]
            rows: list[dict[str, Any]] = []
            header_fields = (
                "FROM DATE SUBJECT MIME-VERSION CONTENT-TYPE "
                "CONTENT-TRANSFER-ENCODING"
            )
            for uid_value in new_uids:
                uid = str(uid_value)
                status, header_data = client.uid(
                    "fetch",
                    uid,
                    f"(X-GM-LABELS BODY.PEEK[HEADER.FIELDS ({header_fields})])",
                )
                if status != "OK":
                    continue
                header = self._fetch_bytes(header_data)
                status, body_data = client.uid(
                    "fetch", uid, "(BODY.PEEK[TEXT]<0.8192>)"
                )
                body = self._fetch_bytes(body_data) if status == "OK" else b""
                message = email.message_from_bytes(header + b"\r\n" + body)
                metadata = b" ".join(
                    item[0] for item in header_data or []
                    if isinstance(item, tuple) and item and isinstance(item[0], bytes)
                )
                rows.append(
                    {
                        "account": alias,
                        "uid": uid,
                        "from": self._decode(message.get("From", "")),
                        "date": self._decode(message.get("Date", "")),
                        "subject": self._decode(message.get("Subject", "")) or "(no subject)",
                        "snippet": self._message_text(message, 2_000),
                        "important": b"\\Important" in metadata,
                    }
                )
            return rows
        except imaplib.IMAP4.error as exc:
            raise RuntimeError(f"Gmail new-mail check failed for account {alias}") from exc
        finally:
            self._close(client)

    def _select_aliases(self, account: str) -> list[str]:
        if account in {"", "all", "both"}:
            return list(self.aliases)
        if account not in self.aliases:
            raise ValueError(f"account must be all or one of: {', '.join(self.aliases)}")
        return [account]

    def _connect(self, alias: str) -> imaplib.IMAP4_SSL:
        credential = self.store.get(alias)
        if not credential:
            raise RuntimeError("Gmail account is not configured")
        username, app_password = credential
        client = imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=20)
        try:
            client.login(username, app_password)
            status, _ = client.select("INBOX", readonly=True)
            if status != "OK":
                raise RuntimeError("Inbox could not be opened read-only")
            return client
        except Exception:
            try:
                client.logout()
            except Exception:
                pass
            raise

    def _search_account(
        self,
        alias: str,
        query: str,
        unread_only: bool,
        since_days: int,
        limit: int,
    ) -> list[dict[str, Any]]:
        client = self._connect(alias)
        try:
            raw_parts = [query] if query else ["in:inbox"]
            if unread_only:
                raw_parts.append("is:unread")
            if since_days:
                raw_parts.append(f"newer_than:{since_days}d")
            raw_query = " ".join(raw_parts).replace('"', " ").replace("\r", " ").replace("\n", " ")[:500]
            
            uids = []
            try:
                status, data = client.uid("search", None, "X-GM-RAW", f'"{raw_query}"')
                if status == "OK":
                    uids = (data[0] or b"").split()
            except Exception:
                uids = []

            # Robust fallback to standard IMAP criteria if X-GM-RAW yielded 0 results
            if not uids:
                try:
                    if unread_only:
                        status, data = client.uid("search", None, "(UNSEEN)")
                    elif query:
                        clean_q = re.sub(r"[^\w\s@.-]", "", query).strip()
                        status, data = client.uid("search", None, f'(OR (SUBJECT "{clean_q}") (FROM "{clean_q}"))')
                    else:
                        status, data = client.uid("search", None, "ALL")
                    if status == "OK":
                        uids = (data[0] or b"").split()
                except Exception:
                    pass

            rows = []
            for uid_bytes in reversed(uids[-limit:]):
                uid = uid_bytes.decode("ascii", errors="ignore")
                status, fetched = client.uid("fetch", uid, "(BODY.PEEK[])")
                if status != "OK":
                    continue
                raw = self._fetch_bytes(fetched)
                if not raw:
                    continue
                message = email.message_from_bytes(raw)
                rows.append(
                    {
                        "account": alias,
                        "uid": uid,
                        "from": self._decode(message.get("From", "")),
                        "date": self._decode(message.get("Date", "")),
                        "subject": self._decode(message.get("Subject", "")) or "(no subject)",
                        "snippet": self._message_text(message, 900),
                    }
                )
            return rows
        except imaplib.IMAP4.error as exc:
            raise RuntimeError(f"Gmail query failed for account {alias}") from exc
        finally:
            self._close(client)

    @staticmethod
    def _fetch_bytes(data: list[Any]) -> bytes:
        for item in data or []:
            if isinstance(item, tuple) and len(item) > 1 and isinstance(item[1], bytes):
                return item[1]
        return b""

    @staticmethod
    def _decode(value: Any) -> str:
        raw = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value or "")
        parts = []
        for fragment, charset in decode_header(raw):
            if isinstance(fragment, bytes):
                parts.append(fragment.decode(charset or "utf-8", errors="replace"))
            else:
                parts.append(fragment)
        return "".join(parts).strip()

    @classmethod
    def _message_text(cls, message: Message, max_chars: int) -> str:
        plain: list[str] = []
        html: list[str] = []
        parts = message.walk() if message.is_multipart() else [message]
        for part in parts:
            if part.get_content_disposition() == "attachment":
                continue
            content_type = part.get_content_type()
            if content_type not in {"text/plain", "text/html"}:
                continue
            payload = part.get_payload(decode=True)
            if not isinstance(payload, bytes):
                continue
            charset = part.get_content_charset() or "utf-8"
            text = payload.decode(charset, errors="replace")
            (plain if content_type == "text/plain" else html).append(text)
        selected = "\n".join(plain or html)
        if not plain:
            selected = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", selected)
            selected = re.sub(r"(?s)<[^>]+>", " ", selected)
            selected = unescape(selected)
        return " ".join(selected.split())[:max_chars] or "(no readable text body)"

    @classmethod
    def _attachment_names(cls, message: Message) -> list[str]:
        result = []
        for part in message.walk():
            filename = part.get_filename()
            if filename:
                result.append(cls._decode(filename)[:200])
        return result[:20]

    @staticmethod
    def _close(client: imaplib.IMAP4_SSL) -> None:
        try:
            client.close()
        except Exception:
            pass
        try:
            client.logout()
        except Exception:
            pass

    @staticmethod
    def _mask_email(value: str) -> str:
        local, _, domain = value.partition("@")
        return f"{local[:2]}***@{domain}" if domain else "configured"

    @staticmethod
    def _safe_error(exc: Exception) -> str:
        if isinstance(exc, imaplib.IMAP4.error):
            return "authentication or IMAP access failed"
        message = str(exc)
        if "configured" in message:
            return "account is not configured"
        return type(exc).__name__
