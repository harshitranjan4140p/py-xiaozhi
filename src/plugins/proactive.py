"""Proactive local Gmail alerts and activity-aware quiet mode."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.awareness import MailPrioritizer, WindowsActivityDetector
from src.logging import get_logger
from src.mcp.tools.gmail import GmailService
from src.plugins.base import Plugin
from src.utils.resource_finder import get_user_data_dir

if TYPE_CHECKING:
    from src.bootstrap.protocols import PluginCommands, PluginContext

logger = get_logger()


class ProactivePlugin(Plugin):
    name = "proactive"
    priority = 40

    def __init__(self) -> None:
        super().__init__()
        self._gmail = GmailService()
        self._activity_detector = WindowsActivityDetector()
        self._prioritizer = MailPrioritizer()
        self._running = False
        self._task: asyncio.Task | None = None
        self._activity = self._activity_detector.snapshot()
        # Publish an initial quiet state, but do not replace the normal Ready
        # status when the user is already available at startup.
        self._last_activity_mode = "" if self._activity.quiet else "available"
        self._conversation_override_until = 0.0
        self._last_announcement_at = 0.0
        self._pending_alerts: list[tuple[str, Any]] = []
        self._uid_state: dict[str, int] = {}
        self._private_executor = ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="ren-private"
        )
        self._state_path: Path = (
            get_user_data_dir() / "awareness" / "proactive_mail_state.json"
        )

    async def setup(self, ctx: PluginContext, cmd: PluginCommands) -> None:
        await super().setup(ctx, cmd)
        from src.core.event_bus import Events

        ctx.event_bus.on(Events.USER_WAKE_WORD, self._on_explicit_wake)

    async def start(self) -> None:
        await super().start()
        if not self._enabled("ENABLED", True):
            logger.info("Proactive awareness is disabled")
            return
        self._running = True
        self._uid_state = self._load_state()
        spawned = self._cmd.spawn(self._run(), name="proactive:awareness")
        self._task = spawned if isinstance(spawned, asyncio.Task) else None
        logger.info("Proactive local awareness started")

    async def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._task = None
        self._private_executor.shutdown(wait=False, cancel_futures=True)
        await super().stop()

    async def _run(self) -> None:
        next_mail_check = 0.0
        try:
            if self._enabled("GMAIL_ENABLED", True):
                await self._initialize_mail_baseline()
            while self._running:
                await self._update_activity()
                now = time.monotonic()
                if self._enabled("GMAIL_ENABLED", True) and now >= next_mail_check:
                    await self._check_mail()
                    poll_seconds = max(30, min(self._integer("GMAIL_POLL_SECONDS", 60), 900))
                    next_mail_check = time.monotonic() + poll_seconds
                await self._announce_if_safe()
                await asyncio.sleep(2.0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Proactive awareness loop stopped: %s", type(exc).__name__, exc_info=True)

    async def _initialize_mail_baseline(self) -> None:
        if self._uid_state:
            return
        try:
            self._uid_state = await self._private_call(self._gmail.latest_uids)
            self._save_state()
            logger.info("Proactive Gmail baseline created; existing mail will stay quiet")
        except Exception as exc:
            logger.warning("Could not create Gmail baseline: %s", type(exc).__name__)

    async def _check_mail(self) -> None:
        for alias in self._gmail.aliases:
            if alias not in self._uid_state:
                try:
                    baselines = await self._private_call(self._gmail.latest_uids)
                    self._uid_state.update(baselines)
                    self._save_state()
                except Exception as exc:
                    logger.warning("Gmail baseline unavailable for %s: %s", alias, type(exc).__name__)
                continue

            try:
                messages = await self._private_call(
                    self._gmail.new_messages_since,
                    alias,
                    self._uid_state[alias],
                    20,
                )
            except Exception as exc:
                logger.warning("Gmail proactive check failed for %s: %s", alias, type(exc).__name__)
                continue

            for message in messages:
                self._uid_state[alias] = max(
                    self._uid_state[alias], int(message.get("uid") or 0)
                )
                assessment = self._prioritizer.assess(message)
                if assessment.priority == "high":
                    self._pending_alerts.append((alias, assessment))
                    await self._ctx.event_bus.emit(
                        self._system_notice_event(),
                        f"High-priority email from {assessment.sender_name}: {assessment.subject}",
                    )
                    logger.info(
                        "Queued high-priority Gmail alert: account=%s uid=%s score=%.1f",
                        alias,
                        message.get("uid"),
                        assessment.score,
                    )
                else:
                    logger.debug(
                        "Kept low-priority Gmail message quiet: account=%s uid=%s",
                        alias,
                        message.get("uid"),
                    )
            if messages:
                self._save_state()

    async def _update_activity(self) -> None:
        if not self._enabled("ACTIVITY_QUIET_MODE", True):
            return
        # This local Win32/registry read is very short. Keeping it on the event
        # loop also prevents Qt's debug executor from logging window metadata.
        snapshot = self._activity_detector.snapshot()
        changed = snapshot.mode != self._last_activity_mode
        self._activity = snapshot

        if changed:
            self._last_activity_mode = snapshot.mode
            if snapshot.quiet:
                await self._ctx.event_bus.emit(
                    self._system_notice_event(),
                    f"Ren quiet mode: {snapshot.reason}. Say Ren to override.",
                )
                logger.info(
                    "Activity quiet mode entered: mode=%s process=%s",
                    snapshot.mode,
                    snapshot.foreground_process,
                )
            else:
                await self._ctx.event_bus.emit(
                    self._system_notice_event(),
                    "Ren is available. Quiet mode ended.",
                )
                logger.info("Activity quiet mode ended")

        if (
            snapshot.quiet
            and time.monotonic() >= self._conversation_override_until
            and (self._ctx.is_listening() or self._ctx.is_speaking())
        ):
            from src.constants.constants import AbortReason

            if self._ctx.is_speaking():
                await self._cmd.abort_speaking(AbortReason.USER_INTERRUPTION)
            if self._ctx.is_listening():
                await self._cmd.stop_listening()

    async def _announce_if_safe(self) -> None:
        if not self._pending_alerts or not self._enabled("SPEAK_HIGH_PRIORITY", True):
            return
        if self._activity.quiet or self._ctx.is_listening() or self._ctx.is_speaking():
            return
        if time.monotonic() - self._last_announcement_at < 20.0:
            return
        alias, assessment = self._pending_alerts.pop(0)
        spoken = self._prioritizer.spoken_alert(alias, assessment)
        self._last_announcement_at = time.monotonic()
        await self._private_call(self._speak_local, spoken)

    async def _on_explicit_wake(self, _wake_word: str = "") -> None:
        # The wake word is explicit permission to converse even while gaming,
        # watching media, or in a call. Quiet mode resumes after two minutes.
        self._conversation_override_until = time.monotonic() + 120.0

    def _load_state(self) -> dict[str, int]:
        try:
            payload = json.loads(self._state_path.read_text(encoding="utf-8"))
            return {
                str(alias): max(0, int(uid))
                for alias, uid in payload.get("last_uids", {}).items()
            }
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return {}

    def _save_state(self) -> None:
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._state_path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"last_uids": self._uid_state}, indent=2),
                encoding="utf-8",
            )
            os.replace(temporary, self._state_path)
        except OSError as exc:
            logger.warning("Could not save proactive Gmail UID state: %s", type(exc).__name__)

    @staticmethod
    def _speak_local(text: str) -> None:
        if sys.platform != "win32":
            return
        try:
            import pythoncom
            import win32com.client

            pythoncom.CoInitialize()
            try:
                speaker = win32com.client.Dispatch("SAPI.SpVoice")
                for voice in speaker.GetVoices():
                    description = voice.GetDescription().casefold()
                    if any(name in description for name in ("zira", "david", "english")):
                        speaker.Voice = voice
                        break
                speaker.Rate = 0
                speaker.Volume = 100
                speaker.Speak(text)
            finally:
                pythoncom.CoUninitialize()
        except Exception as exc:
            logger.warning("Local proactive voice alert failed: %s", type(exc).__name__)

    def _enabled(self, key: str, default: bool) -> bool:
        return bool(
            self._ctx.get_config().get_config(f"PROACTIVE_OPTIONS.{key}", default)
        )

    def _integer(self, key: str, default: int) -> int:
        try:
            return int(
                self._ctx.get_config().get_config(f"PROACTIVE_OPTIONS.{key}", default)
            )
        except (TypeError, ValueError):
            return default

    async def _private_call(self, function, *args):
        """Run sensitive local work without Qt executor result logging."""
        future = self._private_executor.submit(function, *args)
        return await asyncio.wrap_future(future)

    @staticmethod
    def _system_notice_event() -> str:
        from src.core.event_bus import Events

        return Events.SYSTEM_NOTICE
