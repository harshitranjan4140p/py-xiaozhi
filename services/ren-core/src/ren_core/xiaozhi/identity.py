from __future__ import annotations

import hashlib
import json
import platform
import secrets
import uuid
from pathlib import Path

from pydantic import BaseModel, Field

from ren_core.models import AgentRole
from ren_core.security import read_protected_json, write_protected_json


class IdentityRecord(BaseModel):
    role: AgentRole
    device_id: str
    client_id: str
    serial_number: str
    hmac_key: str
    paired: bool = False
    websocket_url: str | None = None
    websocket_token: str | None = None
    mqtt: dict = Field(default_factory=dict)


class IdentityStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)

    def get_or_create(self, role: AgentRole) -> IdentityRecord:
        path = self._path(role)
        if path.exists():
            try:
                return IdentityRecord.model_validate_json(read_protected_json(path))
            except Exception:
                backup = path.with_suffix(".identity.undecryptable")
                if backup.exists():
                    backup.unlink()
                path.replace(backup)
        identity = self._create(role)
        self.save(identity)
        return identity

    def save(self, identity: IdentityRecord) -> None:
        write_protected_json(self._path(identity.role), identity.model_dump_json())

    def reset(self, role: AgentRole) -> IdentityRecord:
        path = self._path(role)
        if path.exists():
            backup = path.with_suffix(".identity.bak")
            path.replace(backup)
        identity = self._create(role)
        self.save(identity)
        return identity

    def _path(self, role: AgentRole) -> Path:
        return self.directory / f"{role.value}.identity"

    @staticmethod
    def _create(role: AgentRole) -> IdentityRecord:
        machine_seed = f"{platform.node()}|{uuid.getnode()}|ren|{role.value}"
        digest = bytearray(hashlib.sha256(machine_seed.encode("utf-8")).digest()[:6])
        digest[0] = (digest[0] | 0x02) & 0xFE
        device_id = ":".join(f"{value:02x}" for value in digest)
        serial_hash = hashlib.sha256((machine_seed + "|serial").encode()).hexdigest()
        return IdentityRecord(
            role=role,
            device_id=device_id,
            client_id=str(uuid.uuid4()),
            serial_number=f"SN-{serial_hash[:8].upper()}-{''.join(f'{v:02x}' for v in digest)}",
            hmac_key=secrets.token_hex(32),
        )

