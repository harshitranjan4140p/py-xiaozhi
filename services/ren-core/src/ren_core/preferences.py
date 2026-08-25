from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator

from .config import AdultModeSettings
from .security import read_protected_json, write_protected_json


CONSENT_VERSION = "2026-08-25"


class AdultModeUpdate(BaseModel):
    enabled: bool
    age_attested_18_plus: bool
    stated_age: int = Field(ge=18, le=120)
    consent_accepted: bool

    @model_validator(mode="after")
    def validate_enabled_consent(self) -> "AdultModeUpdate":
        if self.enabled and not (
            self.age_attested_18_plus and self.consent_accepted
        ):
            raise ValueError(
                "Adult mode requires an 18+ self-attestation and accepted consent"
            )
        return self


@dataclass(slots=True)
class AdultModePreference:
    enabled: bool
    age_attested_18_plus: bool
    stated_age: int
    consent_accepted: bool
    consent_version: str = CONSENT_VERSION
    updated_at: str = ""

    def status(self) -> dict[str, Any]:
        return {
            **asdict(self),
            "age_verification": "self-attested-not-identity-verified",
            "scope": "conversation-only",
            "changes_tool_permissions": False,
            "storage": "local-windows-user-protected",
        }


class PreferenceStore:
    """Small DPAPI-protected store for local user experience preferences."""

    def __init__(self, path: Path, defaults: AdultModeSettings) -> None:
        self.path = path
        self._lock = asyncio.Lock()
        self._adult_mode = AdultModePreference(
            enabled=defaults.enabled,
            age_attested_18_plus=defaults.age_attested_18_plus,
            stated_age=defaults.stated_age,
            consent_accepted=defaults.consent_accepted,
            updated_at=datetime.now(UTC).isoformat(),
        )
        self._load_error = ""

    async def initialize(self) -> None:
        async with self._lock:
            if self.path.exists():
                try:
                    payload = json.loads(read_protected_json(self.path))
                    adult = payload.get("adult_mode") or {}
                    update = AdultModeUpdate.model_validate(adult)
                    self._adult_mode = AdultModePreference(
                        **update.model_dump(),
                        consent_version=str(
                            adult.get("consent_version") or CONSENT_VERSION
                        ),
                        updated_at=str(
                            adult.get("updated_at")
                            or datetime.now(UTC).isoformat()
                        ),
                    )
                    return
                except Exception as exc:
                    self._load_error = str(exc)
            self._write()

    def status(self) -> dict[str, Any]:
        return {
            "adult_mode": self._adult_mode.status(),
            "future_local_model": {
                "installed_by_ren": False,
                "configured": False,
                "active": False,
                "detail": (
                    "No local model is installed or connected. A future "
                    "OpenAI-compatible endpoint can be added separately."
                ),
            },
            "load_error": self._load_error,
        }

    async def update_adult_mode(
        self, update: AdultModeUpdate
    ) -> dict[str, Any]:
        async with self._lock:
            self._adult_mode = AdultModePreference(
                **update.model_dump(),
                consent_version=CONSENT_VERSION,
                updated_at=datetime.now(UTC).isoformat(),
            )
            self._load_error = ""
            self._write()
            return self.status()

    def _write(self) -> None:
        payload = {"adult_mode": asdict(self._adult_mode)}
        write_protected_json(
            self.path,
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        )
