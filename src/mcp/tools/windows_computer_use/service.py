"""Windows Computer Use service for native OS desktop automation."""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

from src.logging import get_logger

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class WindowsComputerUseService:
    """Provides low-level OS automation: mouse clicks, keyboard input, hotkeys, and window control."""

    async def click_payload(self, args: dict[str, Any]) -> str:
        """Click mouse at specified screen coordinates."""
        x = int(args.get("x", 0))
        y = int(args.get("y", 0))
        button = str(args.get("button", "left")).lower()
        clicks = 2 if bool(args.get("double", False)) else int(args.get("clicks", 1))

        try:
            import pyautogui

            pyautogui.click(x=x, y=y, clicks=clicks, button=button)
            return _json(
                {
                    "status": "success",
                    "action": "click",
                    "coordinates": {"x": x, "y": y},
                    "button": button,
                    "clicks": clicks,
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": f"Click failed: {e}"})

    async def type_text_payload(self, args: dict[str, Any]) -> str:
        """Type text into the currently active / focused window."""
        text = str(args.get("text", ""))
        press_enter = bool(args.get("press_enter", False))
        interval = float(args.get("interval", 0.02))

        try:
            import pyautogui
            import pyperclip

            # Use clipboard paste for unicode/special characters for 100% reliability
            pyperclip.copy(text)
            pyautogui.hotkey("ctrl", "v")

            if press_enter:
                await asyncio.sleep(0.1)
                pyautogui.press("enter")

            return _json(
                {
                    "status": "success",
                    "action": "type_text",
                    "characters_typed": len(text),
                    "pressed_enter": press_enter,
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": f"Type text failed: {e}"})

    async def hotkey_payload(self, args: dict[str, Any]) -> str:
        """Press keyboard shortcut or combo (e.g. 'ctrl+c', 'alt+tab', 'win+r', 'esc')."""
        keys_str = str(args.get("keys", "")).strip()
        if not keys_str:
            raise ValueError("keys is required (e.g. 'ctrl+c', 'alt+tab', 'win+d')")

        try:
            import pyautogui

            parts = [k.strip().lower() for k in keys_str.split("+")]
            # Map common names
            key_map = {"win": "winleft", "windows": "winleft", "cmd": "winleft", "super": "winleft"}
            mapped_keys = [key_map.get(k, k) for k in parts]

            pyautogui.hotkey(*mapped_keys)
            return _json(
                {
                    "status": "success",
                    "action": "hotkey",
                    "keys_pressed": keys_str,
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": f"Hotkey execution failed: {e}"})

    async def scroll_payload(self, args: dict[str, Any]) -> str:
        """Scroll mouse wheel up or down."""
        direction = str(args.get("direction", "down")).lower()
        amount = int(args.get("amount", 3))
        clicks = -amount * 120 if direction == "down" else amount * 120

        try:
            import pyautogui

            pyautogui.scroll(clicks)
            return _json(
                {
                    "status": "success",
                    "action": "scroll",
                    "direction": direction,
                    "amount": amount,
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": f"Scroll failed: {e}"})

    async def active_window_info_payload(self, args: dict[str, Any] | None = None) -> str:
        """Get information about the currently focused foreground window and screen resolution."""
        try:
            import pyautogui

            screen_w, screen_h = pyautogui.size()
            cur_x, cur_y = pyautogui.position()

            title = "Unknown"
            pid = 0
            if os.name == "nt":
                import ctypes
                user32 = ctypes.windll.user32
                hwnd = user32.GetForegroundWindow()
                length = user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value

            return _json(
                {
                    "status": "success",
                    "active_window_title": title,
                    "screen_resolution": {"width": screen_w, "height": screen_h},
                    "cursor_position": {"x": cur_x, "y": cur_y},
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": f"Active window query failed: {e}"})
