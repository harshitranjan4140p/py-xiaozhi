from __future__ import annotations

import ipaddress
import logging
import os
import shutil
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

logger = logging.getLogger("ren-core.config")


def _project_root() -> Path | None:
    candidate = Path(__file__).resolve().parents[4]
    if (candidate / "Ren.slnx").exists() or (candidate / ".git").exists():
        return candidate
    return None


def default_data_dir() -> Path:
    """Resolve Ren's local data folder without depending on the system drive.

    Priority: ``REN_DATA_DIR`` environment override, then ``[app] data_dir`` in
    the loaded config, then a project-local ``data`` folder when the source
    tree is detectable, then the legacy ``%LOCALAPPDATA%\\Ren`` location.
    """
    override = os.environ.get("REN_DATA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    project = _project_root()
    if project is not None:
        return (project / "data").resolve()
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return (Path(base) / "Ren").resolve()


def _legacy_data_dir() -> Path | None:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    return (Path(base) / "Ren").resolve()


def _migrate_legacy_data(target: Path) -> None:
    """One-time copy of the legacy ``%LOCALAPPDATA%\\Ren`` store to the
    project-local data folder when the new location is still empty. The
    legacy folder is left untouched so the user can inspect or delete it."""
    legacy = _legacy_data_dir()
    if legacy is not None and legacy != target:
        if not (target / "config.toml").exists() and not (target / "ren.db").exists() and legacy.exists():
            try:
                target.mkdir(parents=True, exist_ok=True)
                shutil.copytree(legacy, target, dirs_exist_ok=True)
                logger.warning("Ren data migrated from %s to %s", legacy, target)
            except Exception as exc:
                logger.warning("Ren legacy data migration from %s failed: %s", legacy, exc)
        # The Codex CLI keeps auth under %USERPROFILE%\\.codex. Follow the
        # same one-time copy so codex login survives the move off the
        # system drive.
        codex_legacy = legacy.parent.parent / ".codex"
        codex_target = target / "codex-home" / ".codex"
        if codex_legacy.exists() and not codex_target.exists():
            try:
                codex_target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(codex_legacy, codex_target, dirs_exist_ok=True)
                logger.warning("Codex CLI home migrated from %s to %s", codex_legacy, codex_target)
            except Exception as exc:
                logger.warning("Codex CLI home migration from %s failed: %s", codex_legacy, exc)


@dataclass(slots=True)
class XiaoZhiSettings:
    ota_url: str = "https://api.tenclass.net/xiaozhi/ota/"
    authorization_url: str = "https://xiaozhi.me/console/agents"
    activation_version: str = "v2"
    protocol: str = "websocket"
    auto_connect: bool = True
    reconnect_max_seconds: int = 30
    wake_word_required: bool = False
    wake_words: tuple[str, ...] = ("ren", "wren", "rain", "रेन")


@dataclass(slots=True)
class ResearchSettings:
    """Defaults for the uninterrupted Research-agent mission chain.

    Research continues only while Ren Core is running and the separately paired
    Research identity is connected. A short handoff delay lets XiaoZhi finalize
    one tool turn before the local director starts the next.
    """

    enabled: bool = True
    continuous: bool = True
    handoff_seconds: int = 5
    interval_minutes: int = 0
    daily_mission_limit: int = 0
    max_sources: int = 6
    notification_threshold: float = 0.82
    daily_notification_limit: int = 0
    quiet_start_hour: int = 22
    quiet_end_hour: int = 8
    topics: tuple[str, ...] = (
        "Choose a fresh useful research direction from the supplied privacy-filtered user interest profile",
        "Ren AI reliability, safe autonomy, memory, and proactive agent architecture",
    )


@dataclass(slots=True)
class TelegramSettings:
    """Telegram Bot API bridge configuration.

    Secret material is deliberately stored in separate local files instead of
    config.toml so it cannot be surfaced through configuration diagnostics.
    """

    enabled: bool = True
    token_file: str = ""
    chat_id_file: str = ""
    poll_timeout_seconds: int = 25
    forward_messages_to_presence: bool = True
    notify_timers: bool = True
    notify_requested_jobs: bool = True
    notify_important_research: bool = True


@dataclass(slots=True)
class ProactiveSpeechSettings:
    enabled: bool = True
    minimum_score: float = 0.82
    quiet_start_hour: int = 22
    quiet_end_hour: int = 8
    focus_session_minutes: int = 45
    sensitive_processes: tuple[str, ...] = (
        "1password", "bitwarden", "keepass", "whatsapp", "signal", "telegram"
    )
    interrupting_processes: tuple[str, ...] = (
        "zoom", "teams", "webex", "obs64", "powerpnt", "vlc", "spotify"
    )


@dataclass(slots=True)
class SpeechSettings:
    asr_provider: str = "xiaozhi-cloud-auto"
    languages: tuple[str, ...] = ("en-IN", "hi-IN")
    transcript_replacements: tuple[tuple[str, str], ...] = ()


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
class FileSettings:
    """Approved absolute roots for the ren.files.* user-file tools.

    An empty list uses the Windows user profile and the Ren project folder.
    """

    roots: tuple[str, ...] = ()


@dataclass(slots=True)
class AntigravitySettings:
    """Google Antigravity CLI (agy) engine settings.

    Ren runs agy in headless print mode using the machine's cached Google
    OAuth session. The auto-approve flag maps to
    ``--dangerously-skip-permissions`` and is only used inside Ren's own
    guardrail boundaries (registered project roots, git branches, audit).
    """

    executable: str = ""
    model: str = ""
    effort: str = ""
    print_timeout_seconds: int = 900
    auto_approve: bool = True
    sandbox: bool = False


@dataclass(slots=True)
class CompanySettings:
    """Autonomous company/quality loop settings.

    ``dry_run`` restricts cycles to read-only audits and ideation until the
    user enables real edits. ``project_roots`` seeds the durable project
    registry on first startup.
    """

    enabled: bool = True
    dry_run: bool = True
    cycle_interval_seconds: int = 1800
    max_consecutive_errors: int = 3
    quiet_start_hour: int = 22
    quiet_end_hour: int = 8
    push_allowed: bool = False
    project_roots: tuple[str, ...] = ()
    missions: tuple[str, ...] = (
        "Ideate and build a small useful game or creative tool",
        "Ideate and build a small SaaS or web application",
        "Create content and marketing assets for Ren projects",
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
    research: ResearchSettings = field(default_factory=ResearchSettings)
    telegram: TelegramSettings = field(default_factory=TelegramSettings)
    proactive_speech: ProactiveSpeechSettings = field(default_factory=ProactiveSpeechSettings)
    speech: SpeechSettings = field(default_factory=SpeechSettings)
    permissions: PermissionSettings = field(default_factory=PermissionSettings)
    adult_mode: AdultModeSettings = field(default_factory=AdultModeSettings)
    files: FileSettings = field(default_factory=FileSettings)
    antigravity: AntigravitySettings = field(default_factory=AntigravitySettings)
    company: CompanySettings = field(default_factory=CompanySettings)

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
        _migrate_legacy_data(settings.data_dir)
        env_path = os.environ.get("REN_CONFIG")
        config_path = Path(env_path) if env_path else settings.data_dir / "config.toml"

    data: dict[str, object] = {}
    if config_path.exists():
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
        app = data.get("app", {})
        if isinstance(app, dict):
            configured_dir = app.get("data_dir")
            if configured_dir:
                settings.data_dir = Path(str(configured_dir)).expanduser().resolve()
        xz = data.get("xiaozhi", {})
        research = data.get("research", {})
        telegram = data.get("telegram", {})
        proactive_speech = data.get("proactive_speech", {})
        speech = data.get("speech", {})
        permissions = data.get("permissions", {})
        adult_mode = data.get("adult_mode", {})
        files = data.get("files", {})
        antigravity = data.get("antigravity", {})
        company = data.get("autocompany", {})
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
            wake_word_required=bool(
                xz.get("wake_word_required", settings.xiaozhi.wake_word_required)
            ),
            wake_words=tuple(
                str(value).strip()
                for value in xz.get("wake_words", settings.xiaozhi.wake_words)
                if str(value).strip()
            ),
        )
        settings.research = ResearchSettings(
            enabled=bool(research.get("enabled", settings.research.enabled)),
            continuous=bool(
                research.get("continuous", settings.research.continuous)
            ),
            handoff_seconds=max(
                1,
                min(
                    int(
                        research.get(
                            "handoff_seconds", settings.research.handoff_seconds
                        )
                    ),
                    60,
                ),
            ),
            interval_minutes=max(
                0,
                min(
                    int(
                        research.get(
                            "interval_minutes", settings.research.interval_minutes
                        )
                    ),
                    10080,
                ),
            ),
            daily_mission_limit=max(
                0,
                min(
                    int(
                        research.get(
                            "daily_mission_limit",
                            settings.research.daily_mission_limit,
                        )
                    ),
                    48,
                ),
            ),
            max_sources=max(
                2,
                min(
                    int(research.get("max_sources", settings.research.max_sources)),
                    8,
                ),
            ),
            notification_threshold=max(
                0.5,
                min(
                    float(
                        research.get(
                            "notification_threshold",
                            settings.research.notification_threshold,
                        )
                    ),
                    1.0,
                ),
            ),
            daily_notification_limit=max(
                0,
                min(
                    int(
                        research.get(
                            "daily_notification_limit",
                            settings.research.daily_notification_limit,
                        )
                    ),
                    96,
                ),
            ),
            quiet_start_hour=max(
                0,
                min(
                    int(
                        research.get(
                            "quiet_start_hour", settings.research.quiet_start_hour
                        )
                    ),
                    23,
                ),
            ),
            quiet_end_hour=max(
                0,
                min(
                    int(
                        research.get(
                            "quiet_end_hour", settings.research.quiet_end_hour
                        )
                    ),
                    23,
                ),
            ),
            topics=tuple(
                str(value).strip()
                for value in research.get("topics", settings.research.topics)
                if str(value).strip()
            )[:24],
        )
        settings.telegram = TelegramSettings(
            enabled=bool(telegram.get("enabled", settings.telegram.enabled)),
            token_file=str(
                telegram.get("token_file", settings.telegram.token_file)
            ).strip(),
            chat_id_file=str(
                telegram.get("chat_id_file", settings.telegram.chat_id_file)
            ).strip(),
            poll_timeout_seconds=max(
                5,
                min(
                    int(
                        telegram.get(
                            "poll_timeout_seconds",
                            settings.telegram.poll_timeout_seconds,
                        )
                    ),
                    50,
                ),
            ),
            forward_messages_to_presence=bool(
                telegram.get(
                    "forward_messages_to_presence",
                    settings.telegram.forward_messages_to_presence,
                )
            ),
            notify_timers=bool(
                telegram.get("notify_timers", settings.telegram.notify_timers)
            ),
            notify_requested_jobs=bool(
                telegram.get(
                    "notify_requested_jobs", settings.telegram.notify_requested_jobs
                )
            ),
            notify_important_research=bool(
                telegram.get(
                    "notify_important_research",
                    settings.telegram.notify_important_research,
                )
            ),
        )
        settings.proactive_speech = ProactiveSpeechSettings(
            enabled=bool(
                proactive_speech.get("enabled", settings.proactive_speech.enabled)
            ),
            minimum_score=max(
                0.0,
                min(
                    float(
                        proactive_speech.get(
                            "minimum_score", settings.proactive_speech.minimum_score
                        )
                    ),
                    1.0,
                ),
            ),
            quiet_start_hour=max(
                0,
                min(
                    int(
                        proactive_speech.get(
                            "quiet_start_hour",
                            settings.proactive_speech.quiet_start_hour,
                        )
                    ),
                    23,
                ),
            ),
            quiet_end_hour=max(
                0,
                min(
                    int(
                        proactive_speech.get(
                            "quiet_end_hour",
                            settings.proactive_speech.quiet_end_hour,
                        )
                    ),
                    23,
                ),
            ),
            focus_session_minutes=max(
                10,
                min(
                    int(
                        proactive_speech.get(
                            "focus_session_minutes",
                            settings.proactive_speech.focus_session_minutes,
                        )
                    ),
                    240,
                ),
            ),
            sensitive_processes=tuple(
                str(value).strip().casefold()
                for value in proactive_speech.get(
                    "sensitive_processes", settings.proactive_speech.sensitive_processes
                )
                if str(value).strip()
            ),
            interrupting_processes=tuple(
                str(value).strip().casefold()
                for value in proactive_speech.get(
                    "interrupting_processes",
                    settings.proactive_speech.interrupting_processes,
                )
                if str(value).strip()
            ),
        )
        replacements = speech.get("transcript_replacements", {})
        settings.speech = SpeechSettings(
            asr_provider=str(
                speech.get("asr_provider", settings.speech.asr_provider)
            ).strip() or settings.speech.asr_provider,
            languages=tuple(
                str(value).strip()
                for value in speech.get("languages", settings.speech.languages)
                if str(value).strip()
            ),
            transcript_replacements=tuple(
                (str(source).strip(), str(target).strip())
                for source, target in (
                    replacements.items() if isinstance(replacements, dict) else ()
                )
                if str(source).strip() and str(target).strip()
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
        settings.files = FileSettings(
            roots=tuple(
                str(value).strip()
                for value in files.get("roots", settings.files.roots)
                if str(value).strip()
            )
        )
        settings.antigravity = AntigravitySettings(
            executable=str(antigravity.get("executable", "")),
            model=str(antigravity.get("model", "")),
            effort=str(antigravity.get("effort", "")),
            print_timeout_seconds=max(
                60,
                min(int(antigravity.get("print_timeout_seconds", 900)), 3600),
            ),
            auto_approve=bool(antigravity.get("auto_approve", True)),
            sandbox=bool(antigravity.get("sandbox", False)),
        )
        settings.company = CompanySettings(
            enabled=bool(company.get("enabled", True)),
            dry_run=bool(company.get("dry_run", True)),
            cycle_interval_seconds=max(
                60,
                min(int(company.get("cycle_interval_seconds", 1800)), 86400),
            ),
            max_consecutive_errors=max(
                1, min(int(company.get("max_consecutive_errors", 3)), 10)
            ),
            quiet_start_hour=max(
                0, min(int(company.get("quiet_start_hour", 22)), 23)
            ),
            quiet_end_hour=max(0, min(int(company.get("quiet_end_hour", 8)), 23)),
            push_allowed=bool(company.get("push_allowed", False)),
            project_roots=tuple(
                str(value).strip()
                for value in company.get("project_roots", ())
                if str(value).strip()
            ),
            missions=tuple(
                str(value).strip()
                for value in company.get("missions", settings.company.missions)
                if str(value).strip()
            )[:8],
        )

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.identity_dir.mkdir(parents=True, exist_ok=True)
    _validate_settings(settings)
    return settings


def _validate_settings(settings: Settings) -> None:
    """Fail startup with a clear message instead of crashing later in a worker.

    An invalid IANA timezone currently raises deep inside the Research runtime,
    and an out-of-range stated age renders the Control Center misleading.
    """
    host = settings.host.strip().strip("[]")
    try:
        is_loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        is_loopback = host.casefold() == "localhost"
    if not is_loopback:
        raise ValueError(
            "config: app.api_host must be a loopback address "
            f"(127.0.0.1, ::1, or localhost), got {settings.host!r}"
        )
    if not (1 <= settings.port <= 65535):
        raise ValueError(
            f"config: app.api_port must be between 1 and 65535, got {settings.port}"
        )
    if settings.xiaozhi.wake_word_required and not settings.xiaozhi.wake_words:
        raise ValueError(
            "config: xiaozhi.wake_words must contain at least one phrase when "
            "wake_word_required is true"
        )
    try:
        ZoneInfo(settings.timezone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(
            f"config: timezone '{settings.timezone}' is not a valid IANA zone "
            "(e.g. 'Asia/Kolkata')"
        ) from exc
    if not (18 <= settings.adult_mode.stated_age <= 120):
        raise ValueError(
            f"config: adult_mode.stated_age must be between 18 and 120, "
            f"got {settings.adult_mode.stated_age}"
        )
