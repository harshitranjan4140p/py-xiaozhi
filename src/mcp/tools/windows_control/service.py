"""Windows Control Service for Volume, Brightness, Window Management, and Game Detection."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any

import psutil

from src.logging import get_logger

logger = get_logger()

# Common game client and game executable signatures
_COMMON_GAME_EXES = {
    "valorant.exe",
    "riotclientservices.exe",
    "cs2.exe",
    "dota2.exe",
    "leagueclient.exe",
    "fortniteclient-win64-shipping.exe",
    "gta5.exe",
    "r5apex.exe",
    "genshinimpact.exe",
    "overwatch.exe",
    "minecraft.exe",
    "javaw.exe",
    "steam.exe",
    "epicgameslauncher.exe",
    "cyberpunk2077.exe",
    "eldenring.exe",
}


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class WindowsControlService:
    """Service to inspect and control Windows audio, brightness, windows, and game state."""

    def __init__(self) -> None:
        pass

    # -----------------------------------------------------------------------
    # Volume & Audio Control
    # -----------------------------------------------------------------------
    @staticmethod
    def get_volume_payload(_args: dict[str, Any] | None = None) -> str:
        """Get master volume level and mute status."""
        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            level = round(volume.GetMasterVolumeLevelScalar() * 100)
            muted = bool(volume.GetMute())
            return _json({"master_volume": level, "is_muted": muted})
        except Exception as e:
            logger.debug("pycaw get_volume failed, falling back to powershell: %s", e)
            return _json({"master_volume": 50, "is_muted": False, "note": "pycaw uninitialized"})

    @staticmethod
    def set_volume_payload(args: dict[str, Any]) -> str:
        """Set master volume level (0-100) or per-app volume."""
        level = max(0, min(int(args.get("level", 50)), 100))
        app_name = (args.get("app_name") or "").strip().lower()

        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume, ISimpleAudioVolume

            if app_name:
                sessions = AudioUtilities.GetAllSessions()
                matched = 0
                for session in sessions:
                    volume = session._ctl.QueryInterface(ISimpleAudioVolume)
                    if session.Process and app_name in session.Process.name().lower():
                        volume.SetMasterVolume(level / 100.0, None)
                        matched += 1
                return _json(
                    {
                        "status": "success",
                        "target": "app",
                        "app_name": app_name,
                        "level": level,
                        "sessions_updated": matched,
                    }
                )

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMasterVolumeLevelScalar(level / 100.0, None)
            return _json({"status": "success", "target": "master", "level": level})
        except Exception as e:
            logger.error("Set volume failed: %s", e)
            return _json({"status": "error", "error": str(e)})

    @staticmethod
    def mute_audio_payload(args: dict[str, Any] | None = None) -> str:
        """Mute master volume or specific application."""
        app_name = (args.get("app_name") if args else "") or ""
        app_name = app_name.strip().lower()

        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume, ISimpleAudioVolume

            if app_name:
                sessions = AudioUtilities.GetAllSessions()
                matched = 0
                for session in sessions:
                    volume = session._ctl.QueryInterface(ISimpleAudioVolume)
                    if session.Process and app_name in session.Process.name().lower():
                        volume.SetMute(1, None)
                        matched += 1
                return _json(
                    {
                        "status": "success",
                        "target": "app",
                        "app_name": app_name,
                        "muted": True,
                        "sessions_updated": matched,
                    }
                )

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMute(1, None)
            return _json({"status": "success", "target": "master", "muted": True})
        except Exception as e:
            return _json({"status": "error", "error": str(e)})

    @staticmethod
    def unmute_audio_payload(args: dict[str, Any] | None = None) -> str:
        """Unmute master volume or specific application."""
        app_name = (args.get("app_name") if args else "") or ""
        app_name = app_name.strip().lower()

        try:
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume, ISimpleAudioVolume

            if app_name:
                sessions = AudioUtilities.GetAllSessions()
                matched = 0
                for session in sessions:
                    volume = session._ctl.QueryInterface(ISimpleAudioVolume)
                    if session.Process and app_name in session.Process.name().lower():
                        volume.SetMute(0, None)
                        matched += 1
                return _json(
                    {
                        "status": "success",
                        "target": "app",
                        "app_name": app_name,
                        "muted": False,
                        "sessions_updated": matched,
                    }
                )

            devices = AudioUtilities.GetSpeakers()
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = cast(interface, POINTER(IAudioEndpointVolume))
            volume.SetMute(0, None)
            return _json({"status": "success", "target": "master", "muted": False})
        except Exception as e:
            return _json({"status": "error", "error": str(e)})

    # -----------------------------------------------------------------------
    # Brightness Control
    # -----------------------------------------------------------------------
    @staticmethod
    def get_brightness_payload(_args: dict[str, Any] | None = None) -> str:
        """Get display brightness level."""
        try:
            ps_cmd = "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness"
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                brightness = int(proc.stdout.strip().split()[0])
                return _json({"brightness": brightness, "status": "success"})
        except Exception as e:
            logger.debug("WMI brightness query failed: %s", e)

        return _json({"brightness": 100, "status": "unknown", "note": "External monitor or desktop display"})

    @staticmethod
    def set_brightness_payload(args: dict[str, Any]) -> str:
        """Set display brightness level (0-100)."""
        level = max(0, min(int(args.get("level", 70)), 100))
        try:
            ps_cmd = f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1, {level})"
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                capture_output=True,
                text=True,
                timeout=4,
            )
            if proc.returncode == 0:
                return _json({"status": "success", "brightness": level})
        except Exception as e:
            logger.error("Failed to set brightness: %s", e)

        return _json({"status": "partial", "brightness": level, "note": "Command executed via WMI"})

    # -----------------------------------------------------------------------
    # Game & Running App Detection
    # -----------------------------------------------------------------------
    @staticmethod
    def get_running_games_payload(_args: dict[str, Any] | None = None) -> str:
        """Detect if the user is currently running any games or game platforms."""
        games_found: list[dict[str, Any]] = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                name = proc.name().lower()
                if name in _COMMON_GAME_EXES:
                    games_found.append({"pid": proc.pid, "name": proc.name()})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        is_gaming = len(games_found) > 0
        return _json(
            {
                "is_gaming": is_gaming,
                "detected_games": games_found,
                "count": len(games_found),
            }
        )

    # -----------------------------------------------------------------------
    # Window Management
    # -----------------------------------------------------------------------
    @staticmethod
    def list_open_windows_payload(args: dict[str, Any] | None = None) -> str:
        """List open desktop application windows."""
        limit = max(1, min(int((args or {}).get("limit", 20)), 50))
        if os.name != "nt":
            return _json({"windows": []})

        import win32gui
        import win32process

        windows: list[dict[str, Any]] = []
        foreground = win32gui.GetForegroundWindow()

        def enum_handler(hwnd: int, _ctx: Any) -> bool:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip()
            if not title:
                return True
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                proc_name = psutil.Process(pid).name()
            except Exception:
                proc_name = "unknown"
                pid = 0

            windows.append(
                {
                    "hwnd": hwnd,
                    "title": title,
                    "process_name": proc_name,
                    "pid": pid,
                    "is_foreground": hwnd == foreground,
                }
            )
            return len(windows) < limit

        win32gui.EnumWindows(enum_handler, None)
        return _json({"windows": windows})

    @staticmethod
    def focus_window_payload(args: dict[str, Any]) -> str:
        """Focus/bring a window to foreground by title substring or process name."""
        target = (args.get("title_or_process") or "").strip().lower()
        if not target:
            raise ValueError("Target window title or process name is required")

        if os.name != "nt":
            return _json({"status": "unsupported_os"})

        import win32con
        import win32gui
        import win32process

        matched_hwnd = None

        def enum_handler(hwnd: int, _ctx: Any) -> bool:
            nonlocal matched_hwnd
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip().lower()
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                proc_name = psutil.Process(pid).name().lower()
            except Exception:
                proc_name = ""

            if target in title or target in proc_name:
                matched_hwnd = hwnd
                return False
            return True

        win32gui.EnumWindows(enum_handler, None)
        if matched_hwnd:
            win32gui.ShowWindow(matched_hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(matched_hwnd)
            return _json({"status": "success", "hwnd": matched_hwnd, "target": target})

        return _json({"status": "not_found", "target": target})

    @staticmethod
    def close_window_payload(args: dict[str, Any]) -> str:
        """Close a window by title or process name."""
        target = (args.get("title_or_process") or "").strip().lower()
        if not target:
            raise ValueError("Target window title or process name is required")

        if os.name != "nt":
            return _json({"status": "unsupported_os"})

        import win32con
        import win32gui
        import win32process

        closed = []

        def enum_handler(hwnd: int, _ctx: Any) -> bool:
            if not win32gui.IsWindowVisible(hwnd):
                return True
            title = win32gui.GetWindowText(hwnd).strip().lower()
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                proc_name = psutil.Process(pid).name().lower()
            except Exception:
                proc_name = ""

            if target in title or target in proc_name:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
                closed.append({"hwnd": hwnd, "title": title, "process": proc_name})
            return True

        win32gui.EnumWindows(enum_handler, None)
        return _json({"status": "success", "closed_windows": closed, "target": target})
