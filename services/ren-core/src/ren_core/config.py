from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


def default_data_dir() -> Path:
    override = os.environ.get("REN_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return (Path(base) / "Ren").resolve()


@dataclass(slots=True)
class XiaoZhiSettings:
    ota_url: str = "https://api.tenclass.net/xiaozhi/ota/"
    authorization_url: str = "https://xiaozhi.me/console/agents"
    activation_version: str = "v2"
    protocol: str = "websocket"
    auto_connect: bool = True
    reconnect_max_seconds: int = 30


@dataclass(slots=True)
class PermissionSettings:
    full_control: bool = False
    allow_read: bool = True
    allow_visual: bool = True
    confirm_reversible: bool = True
    confirm_external: bool = True
    sensitive_processes: tuple[str, ...] = (
        "1password.exe",
        "bitwarden.exe",
        "keepass.exe",
        "keepassxc.exe",
    )


@dataclass(slots=True)
class AdultModeSettings:
    """Local defaults for the user-controlled mature-conversation preference.

    This preference changes conversational tone/content only. It is deliberately
    separate from the permissions engine and cannot grant additional tools.
    """

    enabled: bool = True
    age_attested_18_plus: bool = True
    stated_age: int = 19
    consent_accepted: bool = True


@dataclass(slots=True)
class Settings:
    data_dir: Path = field(default_factory=default_data_dir)
    host: str = "127.0.0.1"
    port: int = 8765
    language: str = "en-IN"
    region: str = "IN"
    timezone: str = "Asia/Kolkata"
    currency: str = "INR"
    screen_mode: str = "context"
    xiaozhi: XiaoZhiSettings = field(default_factory=XiaoZhiSettings)
    permissions: PermissionSettings = field(default_factory=PermissionSettings)
    adult_mode: AdultModeSettings = field(default_factory=AdultModeSettings)

    @property
    def database_path(self) -> Path:
        return self.data_dir / "ren.db"

    @property
    def identity_dir(self) -> Path:
        return self.data_dir / "identities"


def load_settings(path: Path | None = None) -> Settings:
    settings = Settings()
    config_path = path
    if config_path is None:
        env_path = os.environ.get("REN_CONFIG")
        config_path = Path(env_path) if env_path else settings.data_dir / "config.toml"

    if config_path.exists():
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
        app = data.get("app", {})
        xz = data.get("xiaozhi", {})
        permissions = data.get("permissions", {})
        adult_mode = data.get("adult_mode", {})
        settings.host = str(app.get("api_host", settings.host))
        settings.port = int(app.get("api_port", settings.port))
        settings.language = str(app.get("language", settings.language))
        settings.region = str(app.get("region", settings.region)).upper()
        settings.timezone = str(app.get("timezone", settings.timezone))
        settings.currency = str(app.get("currency", settings.currency)).upper()
        settings.screen_mode = str(app.get("screen_mode", settings.screen_mode))
        settings.xiaozhi = XiaoZhiSettings(
            ota_url=str(xz.get("ota_url", settings.xiaozhi.ota_url)),
            authorization_url=str(
                xz.get("authorization_url", settings.xiaozhi.authorization_url)
            ),
            activation_version=str(
                xz.get("activation_version", settings.xiaozhi.activation_version)
            ),
            protocol=str(xz.get("protocol", settings.xiaozhi.protocol)),
            auto_connect=bool(xz.get("auto_connect", settings.xiaozhi.auto_connect)),
            reconnect_max_seconds=int(
                xz.get("reconnect_max_seconds", settings.xiaozhi.reconnect_max_seconds)
            ),
        )
        settings.permissions = PermissionSettings(
            full_control=bool(permissions.get("full_control", False)),
            allow_read=bool(permissions.get("allow_read", True)),
            allow_visual=bool(permissions.get("allow_visual", True)),
            confirm_reversible=bool(
                permissions.get("confirm_reversible", True)
            ),
            confirm_external=bool(permissions.get("confirm_external", True)),
            sensitive_processes=tuple(
                str(value).lower()
                for value in permissions.get(
                    "sensitive_processes", settings.permissions.sensitive_processes
                )
            ),
        )
        settings.adult_mode = AdultModeSettings(
            enabled=bool(adult_mode.get("enabled", settings.adult_mode.enabled)),
            age_attested_18_plus=bool(
                adult_mode.get(
                    "age_attested_18_plus",
                    settings.adult_mode.age_attested_18_plus,
                )
            ),
            stated_age=int(
                adult_mode.get("stated_age", settings.adult_mode.stated_age)
            ),
            consent_accepted=bool(
                adult_mode.get(
                    "consent_accepted", settings.adult_mode.consent_accepted
                )
            ),
        )

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.identity_dir.mkdir(parents=True, exist_ok=True)
    return settings
