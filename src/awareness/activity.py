"""Read local Windows activity without taking screenshots."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class ActivitySnapshot:
    mode: str = "available"
    reason: str = "No special foreground activity detected"
    foreground_process: str = "unknown"
    foreground_title: str = ""
    microphone_app: str | None = None

    @property
    def quiet(self) -> bool:
        # Activity is informational only. It never suppresses listening,
        # speech, wake words, or proactive alerts.
        return False

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["quiet"] = self.quiet
        payload["source"] = "Windows process, foreground-window, and microphone state"
        payload["uses_screenshot"] = False
        return payload


class WindowsActivityDetector:
    """Classifies foreground activity using local Windows metadata only."""

    _BROWSERS = {
        "brave.exe",
        "chrome.exe",
        "firefox.exe",
        "msedge.exe",
        "opera.exe",
        "vivaldi.exe",
    }
    _GAME_PROCESSES = {
        "valorant.exe",
        "valorant-win64-shipping.exe",
    }
    _COMMUNICATION_PROCESSES = {
        "discord.exe",
        "whatsapp.exe",
        "whatsapp.root.exe",
    }
    _COMMUNICATION_TITLES = ("discord", "whatsapp")
    _CALL_APPS = ("discord", "zoom", "teams", "skype")

    def snapshot(self) -> ActivitySnapshot:
        if os.name != "nt":
            return ActivitySnapshot(reason="Activity classification is currently Windows-only")

        process, title = self._foreground()
        folded_process = process.casefold()
        folded_title = title.casefold()

        microphone_app = self._active_call_microphone_app()
        if microphone_app:
            return ActivitySnapshot(
                mode="call",
                reason=f"{microphone_app} is actively using the microphone",
                foreground_process=process,
                foreground_title=title,
                microphone_app=microphone_app,
            )

        if folded_process in self._GAME_PROCESSES or (
            "valorant" in folded_process or "valorant" in folded_title
        ):
            return ActivitySnapshot(
                mode="game",
                reason="Valorant is the foreground activity",
                foreground_process=process,
                foreground_title=title,
            )

        if folded_process in self._BROWSERS and self._is_media_title(folded_title):
            return ActivitySnapshot(
                mode="media",
                reason="A media page is in the foreground",
                foreground_process=process,
                foreground_title=title,
            )

        if folded_process in self._COMMUNICATION_PROCESSES or any(
            marker in folded_title for marker in self._COMMUNICATION_TITLES
        ):
            return ActivitySnapshot(
                mode="communication",
                reason="Discord or WhatsApp is in the foreground",
                foreground_process=process,
                foreground_title=title,
            )

        return ActivitySnapshot(
            foreground_process=process,
            foreground_title=title,
        )

    @staticmethod
    def _foreground() -> tuple[str, str]:
        try:
            import psutil
            import win32gui
            import win32process

            window = win32gui.GetForegroundWindow()
            title = win32gui.GetWindowText(window).strip()[:300]
            _, pid = win32process.GetWindowThreadProcessId(window)
            process = psutil.Process(pid).name()
            return process, title
        except Exception:
            return "unknown", ""

    @staticmethod
    def _is_media_title(title: str) -> bool:
        markers = (
            "youtube",
            "netflix",
            "prime video",
            "hotstar",
            "disney+",
            "twitch",
        )
        return any(marker in title for marker in markers)

    def _active_call_microphone_app(self) -> str | None:
        """Use Windows privacy telemetry to detect a live Discord/call mic session."""
        try:
            import winreg
        except ImportError:
            return None

        base_path = (
            r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
            r"\ConsentStore\microphone\NonPackaged"
        )
        latest_by_app: dict[str, tuple[int, int]] = {}
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base_path) as base:
                index = 0
                while True:
                    try:
                        child_name = winreg.EnumKey(base, index)
                    except OSError:
                        break
                    index += 1
                    folded = child_name.casefold()
                    app = next((name for name in self._CALL_APPS if name in folded), None)
                    if not app:
                        continue
                    try:
                        with winreg.OpenKey(base, child_name) as child:
                            started = int(winreg.QueryValueEx(child, "LastUsedTimeStart")[0] or 0)
                            stopped = int(winreg.QueryValueEx(child, "LastUsedTimeStop")[0] or 0)
                    except (OSError, TypeError, ValueError):
                        continue
                    previous = latest_by_app.get(app, (0, 0))
                    if max(started, stopped) > max(previous):
                        latest_by_app[app] = (started, stopped)
        except OSError:
            return None

        for app, (started, stopped) in latest_by_app.items():
            if started > 0 and (stopped == 0 or started > stopped):
                return "Microsoft Teams" if app == "teams" else app.title()
        return None
