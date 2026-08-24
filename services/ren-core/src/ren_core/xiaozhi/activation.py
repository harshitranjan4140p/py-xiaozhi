from __future__ import annotations

import asyncio
import hashlib
import hmac
import socket
from dataclasses import dataclass
from typing import Any

import httpx

from ren_core.config import XiaoZhiSettings

from .identity import IdentityRecord, IdentityStore


@dataclass(slots=True)
class ActivationView:
    paired: bool
    code: str | None
    message: str
    challenge: str | None
    websocket_url: str | None
    expires_hint_seconds: int = 300


class XiaoZhiActivationClient:
    APP_VERSION = "0.1.0"
    BOARD_TYPE = "bread-compact-wifi"

    def __init__(self, settings: XiaoZhiSettings, store: IdentityStore) -> None:
        self.settings = settings
        self.store = store

    async def request_configuration(
        self, identity: IdentityRecord
    ) -> ActivationView:
        headers = self._headers(identity)
        payload = {
            "application": {
                "version": self.APP_VERSION,
                "elf_sha256": identity.hmac_key,
            },
            "board": {
                "type": self.BOARD_TYPE,
                "name": "ren-windows",
                "ip": self._local_ip(),
                "mac": identity.device_id,
            },
        }
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            response = await client.post(
                self.settings.ota_url, headers=headers, json=payload
            )
            response.raise_for_status()
            data = response.json()

        websocket = data.get("websocket") or {}
        identity.websocket_url = websocket.get("url") or identity.websocket_url
        identity.websocket_token = websocket.get("token") or identity.websocket_token
        identity.mqtt = data.get("mqtt") or identity.mqtt
        activation = data.get("activation")
        if not activation:
            identity.paired = True
            self.store.save(identity)
            return ActivationView(
                paired=True,
                code=None,
                message="Device is already authorized by XiaoZhi",
                challenge=None,
                websocket_url=identity.websocket_url,
            )

        identity.paired = False
        self.store.save(identity)
        code = str(activation.get("code") or "").strip() or None
        return ActivationView(
            paired=False,
            code=code,
            message=str(activation.get("message") or "Enter the code in XiaoZhi"),
            challenge=activation.get("challenge"),
            websocket_url=identity.websocket_url,
        )

    async def wait_until_paired(
        self,
        identity: IdentityRecord,
        activation: ActivationView,
        *,
        max_attempts: int = 60,
        interval_seconds: float = 5,
    ) -> bool:
        if activation.paired:
            return True
        if not activation.challenge or not activation.code:
            return False
        signature = hmac.new(
            identity.hmac_key.encode("utf-8"),
            activation.challenge.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        payload = {
            "Payload": {
                "algorithm": "hmac-sha256",
                "serial_number": identity.serial_number,
                "challenge": activation.challenge,
                "hmac": signature,
            }
        }
        url = f"{self.settings.ota_url.rstrip('/')}/activate"
        headers = {
            "Activation-Version": "2",
            "Device-Id": identity.device_id,
            "Client-Id": identity.client_id,
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            for _ in range(max_attempts):
                response = await client.post(url, headers=headers, json=payload)
                if response.status_code == 200:
                    identity.paired = True
                    self.store.save(identity)
                    await self.request_configuration(identity)
                    return True
                if response.status_code not in {202, 404}:
                    response.raise_for_status()
                await asyncio.sleep(interval_seconds)
        return False

    def _headers(self, identity: IdentityRecord) -> dict[str, str]:
        headers = {
            "Device-Id": identity.device_id,
            "Client-Id": identity.client_id,
            "Content-Type": "application/json",
            "User-Agent": f"{self.BOARD_TYPE}/Ren-{self.APP_VERSION}",
            "Accept-Language": "en-US",
        }
        if self.settings.activation_version == "v2":
            headers["Activation-Version"] = self.APP_VERSION
        return headers

    @staticmethod
    def _local_ip() -> str:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
                connection.connect(("8.8.8.8", 80))
                return str(connection.getsockname()[0])
        except OSError:
            return "127.0.0.1"

