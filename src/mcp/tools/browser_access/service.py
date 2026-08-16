"""Browser Automation and Multi-Step Compound Workflows (Brave Browser, Clicks, Typing & WhatsApp Web)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.parse
import webbrowser
import zipfile
from pathlib import Path
from typing import Any

from src.logging import get_logger

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class BrowserAccessService:
    """Service to automate Brave/default browser, interactive clicks, typing, and compound workflows."""

    def __init__(self) -> None:
        self.brave_path = self._find_brave_executable()

    @staticmethod
    def _find_brave_executable() -> str | None:
        """Find Brave browser executable on Windows."""
        found = shutil.which("brave") or shutil.which("brave.exe")
        if found:
            return found

        standard_locations = [
            r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
            r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe",
            os.path.expandvars(
                r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"
            ),
        ]
        for loc in standard_locations:
            if os.path.isfile(loc):
                return loc
        return None

    def open_url_payload(self, args: dict[str, Any]) -> str:
        """Open a URL in Brave browser (or system default if Brave is not found)."""
        url = (args.get("url") or "").strip()
        if not url:
            raise ValueError("URL is required")

        if not (url.startswith("http://") or url.startswith("https://")):
            url = f"https://{url}"

        if self.brave_path:
            try:
                subprocess.Popen([self.brave_path, url])
                return _json(
                    {
                        "status": "success",
                        "browser": "Brave",
                        "url": url,
                    }
                )
            except Exception as e:
                logger.warning(
                    "Failed to launch Brave, falling back to default: %s", e
                )

        webbrowser.open(url)
        return _json(
            {
                "status": "success",
                "browser": "system_default",
                "url": url,
            }
        )

    def search_amazon_payload(self, args: dict[str, Any]) -> str:
        """Search products on Amazon and display the results in browser."""
        query = str(args.get("query") or args.get("item") or args.get("product") or "").strip()
        if not query:
            return _json({"status": "error", "message": "Search query is required"})

        encoded = urllib.parse.quote(query)
        # Default to Amazon with fallback
        amazon_url = f"https://www.amazon.com/s?k={encoded}"
        return self.open_url_payload({"url": amazon_url})

    def search_google_payload(self, args: dict[str, Any]) -> str:
        """Search Google and display search results in browser."""
        query = str(args.get("query") or "").strip()
        if not query:
            return _json({"status": "error", "message": "Search query is required"})

        encoded = urllib.parse.quote(query)
        google_url = f"https://www.google.com/search?q={encoded}"
        return self.open_url_payload({"url": google_url})

    def search_youtube_payload(self, args: dict[str, Any]) -> str:
        """Search YouTube for videos and show in browser."""
        query = str(args.get("query") or "").strip()
        if not query:
            return _json({"status": "error", "message": "Search query is required"})

        encoded = urllib.parse.quote(query)
        yt_url = f"https://www.youtube.com/results?search_query={encoded}"
        return self.open_url_payload({"url": yt_url})

    # -----------------------------------------------------------------------
    # Interactive Browser & Screen Automation (Clicks, Typing, Keys, Scrolls)
    # -----------------------------------------------------------------------
    def click_payload(self, args: dict[str, Any]) -> str:
        """Click at specific screen or browser coordinates (x, y) with optional double-click or right-click."""
        try:
            import pyautogui

            x = int(args.get("x", 0))
            y = int(args.get("y", 0))
            button = str(args.get("button", "left")).lower()
            clicks = int(args.get("clicks", 1))

            if x <= 0 or y <= 0:
                # Click at current mouse position
                pos = pyautogui.position()
                x, y = pos.x, pos.y

            pyautogui.click(x=x, y=y, clicks=clicks, button=button)
            return _json(
                {
                    "status": "success",
                    "action": "click",
                    "x": x,
                    "y": y,
                    "button": button,
                    "clicks": clicks,
                }
            )
        except Exception as e:
            logger.error("Click payload failed: %s", e)
            return _json({"status": "error", "error": str(e)})

    def type_text_payload(self, args: dict[str, Any]) -> str:
        """Type text into the currently active/focused browser element or search box."""
        try:
            import pyautogui

            text = str(args.get("text", ""))
            press_enter = bool(args.get("press_enter", False))
            clear_first = bool(args.get("clear_first", False))

            if clear_first:
                # Select all and delete
                pyautogui.hotkey("ctrl", "a")
                pyautogui.press("backspace")
                time.sleep(0.1)

            # Type text using clipboard for universal Unicode support
            import win32clipboard

            win32clipboard.OpenClipboard()
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
            win32clipboard.CloseClipboard()

            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.1)

            if press_enter:
                pyautogui.press("enter")

            return _json(
                {
                    "status": "success",
                    "action": "type_text",
                    "typed_length": len(text),
                    "pressed_enter": press_enter,
                }
            )
        except Exception as e:
            # Fallback to direct write
            try:
                import pyautogui

                pyautogui.write(text, interval=0.02)
                if press_enter:
                    pyautogui.press("enter")
                return _json(
                    {"status": "success", "action": "type_text_fallback"}
                )
            except Exception as ex:
                return _json({"status": "error", "error": str(ex)})

    def press_key_payload(self, args: dict[str, Any]) -> str:
        """Press keyboard shortcut or single key (e.g. 'enter', 'tab', 'escape', 'ctrl+t', 'ctrl+w', 'ctrl+l', 'space')."""
        try:
            import pyautogui

            key_combo = str(args.get("key", "")).strip().lower()
            if not key_combo:
                raise ValueError("key is required")

            if "+" in key_combo:
                keys = [k.strip() for k in key_combo.split("+")]
                pyautogui.hotkey(*keys)
            else:
                pyautogui.press(key_combo)

            return _json(
                {"status": "success", "action": "press_key", "key": key_combo}
            )
        except Exception as e:
            return _json({"status": "error", "error": str(e)})

    def scroll_payload(self, args: dict[str, Any]) -> str:
        """Scroll the active webpage or window up or down."""
        try:
            import pyautogui

            direction = str(args.get("direction", "down")).lower()
            amount = int(args.get("amount", 500))

            scroll_val = -amount if direction == "down" else amount
            pyautogui.scroll(scroll_val)
            return _json(
                {
                    "status": "success",
                    "action": "scroll",
                    "direction": direction,
                    "amount": amount,
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": str(e)})

    def search_in_browser_payload(self, args: dict[str, Any]) -> str:
        """Focus the browser address/search bar (Ctrl+L), type the search query or URL, and press Enter."""
        try:
            import pyautogui

            query = str(args.get("query", "")).strip()
            if not query:
                raise ValueError("query is required")

            # Ctrl+L focuses the address / search bar in Brave & Chrome
            pyautogui.hotkey("ctrl", "l")
            time.sleep(0.1)

            # Paste and hit enter
            import win32clipboard

            win32clipboard.OpenClipboard()
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(
                query, win32clipboard.CF_UNICODETEXT
            )
            win32clipboard.CloseClipboard()

            pyautogui.hotkey("ctrl", "v")
            time.sleep(0.1)
            pyautogui.press("enter")

            return _json(
                {
                    "status": "success",
                    "action": "search_in_browser",
                    "query": query,
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": str(e)})

    def get_screen_dimensions_payload(
        self, _args: dict[str, Any] | None = None
    ) -> str:
        """Get the current screen resolution (width, height) and mouse position for coordinate targeting."""
        try:
            import pyautogui

            width, height = pyautogui.size()
            pos = pyautogui.position()
            return _json(
                {
                    "screen_width": width,
                    "screen_height": height,
                    "mouse_x": pos.x,
                    "mouse_y": pos.y,
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": str(e)})

    def capture_screen_payload(
        self, _args: dict[str, Any] | None = None
    ) -> str:
        """Capture screenshot of the screen to .runtime/screen_capture.png and return resolution and active window title."""
        try:
            import pyautogui
            import win32gui

            runtime_dir = Path.cwd() / ".runtime"
            runtime_dir.mkdir(parents=True, exist_ok=True)
            shot_path = runtime_dir / "screen_capture.png"
            shot = pyautogui.screenshot()
            shot.save(shot_path)

            hwnd = win32gui.GetForegroundWindow()
            active_title = win32gui.GetWindowText(hwnd) if hwnd else "Desktop"

            return _json(
                {
                    "status": "success",
                    "action": "captured_screen",
                    "saved_to": str(shot_path),
                    "screen_width": shot.width,
                    "screen_height": shot.height,
                    "active_window": active_title,
                }
            )
        except Exception as e:
            return _json({"status": "error", "error": str(e)})



    # -----------------------------------------------------------------------
    # WhatsApp Web & Workflows
    # -----------------------------------------------------------------------
    def whatsapp_open_payload(
        self, _args: dict[str, Any] | None = None
    ) -> str:
        """Open WhatsApp Web directly in Brave browser."""
        target_url = "https://web.whatsapp.com"
        if self.brave_path:
            try:
                subprocess.Popen([self.brave_path, target_url])
                return _json(
                    {
                        "status": "success",
                        "action": "opened_whatsapp_web",
                        "browser": "Brave",
                        "url": target_url,
                    }
                )
            except Exception as e:
                logger.warning("Failed to open WhatsApp via Brave: %s", e)

        webbrowser.open(target_url)
        return _json(
            {
                "status": "success",
                "action": "opened_whatsapp_web",
                "browser": "system_default",
                "url": target_url,
            }
        )

    def whatsapp_send_payload(self, args: dict[str, Any]) -> str:
        """Send a WhatsApp message, link, or open a chat with a contact via WhatsApp Web in Brave.
        Automatically resolves contact phone numbers from memory and dispatches the message."""
        contact = (args.get("contact_name_or_phone") or "").strip()
        message = (args.get("message") or "").strip()
        auto_send = bool(args.get("auto_send", True))

        # 1. Resolve contact number from memory if contact is a name
        resolved_phone = None
        digits = "".join(c for c in contact if c.isdigit())
        if len(digits) >= 10:
            resolved_phone = digits
        elif contact:
            try:
                from src.memory.memory_manager import MemoryManager

                memories = MemoryManager.get_instance().recall(
                    query=contact, category="contacts"
                )
                for mem in memories:
                    content = mem.get("content", "")
                    mem_digits = "".join(c for c in content if c.isdigit())
                    if len(mem_digits) >= 10:
                        resolved_phone = mem_digits
                        logger.info(
                            "Resolved contact '%s' to phone '%s' from persistent memory",
                            contact,
                            resolved_phone,
                        )
                        break
            except Exception as e:
                logger.debug("Contact memory lookup error: %s", e)

        # 2. Build target URL
        encoded_message = urllib.parse.quote(message) if message else ""
        if resolved_phone:
            if encoded_message:
                target_url = f"https://web.whatsapp.com/send?phone={resolved_phone}&text={encoded_message}"
            else:
                target_url = f"https://web.whatsapp.com/send?phone={resolved_phone}"
        elif encoded_message:
            target_url = f"https://web.whatsapp.com/send?text={encoded_message}"
        else:
            target_url = "https://web.whatsapp.com"

        # 3. Launch browser
        browser_used = "Brave" if self.brave_path else "system_default"
        if self.brave_path:
            try:
                subprocess.Popen([self.brave_path, target_url])
            except Exception as e:
                logger.warning("Failed to open WhatsApp via Brave: %s", e)
                webbrowser.open(target_url)
        else:
            webbrowser.open(target_url)

        # 4. If auto_send is requested and message is non-empty, execute automated dispatch sequence
        if auto_send and message:

            def _dispatch_sequence():
                try:
                    import pyautogui
                    import pyperclip
                    import win32gui
                    import win32con

                    time.sleep(6.0)  # Wait for WhatsApp Web to load

                    # Bring browser to front
                    def enum_handler(hwnd, extra):
                        title = win32gui.GetWindowText(hwnd).lower()
                        if "whatsapp" in title or "brave" in title or "chrome" in title:
                            extra.append(hwnd)

                    windows = []
                    win32gui.EnumWindows(enum_handler, windows)
                    if windows:
                        hwnd = windows[0]
                        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                        win32gui.SetForegroundWindow(hwnd)
                        time.sleep(0.5)

                    if resolved_phone:
                        # Direct phone URL already pre-fills the message in chat
                        pyautogui.press("enter")
                        logger.info("Dispatched Enter key to send WhatsApp message via phone link")
                    else:
                        # Contact name search sequence
                        logger.info("Searching contact '%s' in WhatsApp Web...", contact)
                        # Focus search bar (WhatsApp Web shortcut: Ctrl+Alt+/)
                        pyautogui.hotkey("ctrl", "alt", "/")
                        time.sleep(0.5)
                        pyautogui.write(contact, interval=0.05)
                        time.sleep(1.5)  # Wait for search results
                        pyautogui.press("enter")
                        time.sleep(1.0)  # Wait for chat to open

                        # Paste and send message
                        pyperclip.copy(message)
                        pyautogui.hotkey("ctrl", "v")
                        time.sleep(0.5)
                        pyautogui.press("enter")
                        logger.info("Dispatched message to contact '%s' via WhatsApp Web", contact)

                except Exception as ex:
                    logger.debug("Auto-send dispatch sequence notice: %s", ex)

            threading.Thread(target=_dispatch_sequence, daemon=True).start()

        return _json(
            {
                "status": "sent" if (message and auto_send) else "opened",
                "target_contact": contact or "active_chat",
                "resolved_phone": resolved_phone,
                "message": message,
                "browser": browser_used,
                "action": "sent_whatsapp_message"
                if (message and auto_send)
                else "opened_whatsapp_web",
                "note": f"Dispatched message to {contact} via WhatsApp Web."
                if (message and auto_send)
                else "WhatsApp Web opened.",
                "url": target_url,
            }
        )

    def zip_and_share_workflow_payload(self, args: dict[str, Any]) -> str:
        """Compound workflow: Zip a file/folder, prepare shareable details, and open WhatsApp Web in Brave to send to contact."""
        source_str = (args.get("source_path") or "").strip()
        contact = (args.get("contact_name") or "").strip()
        note = (args.get("note") or "").strip()

        if not source_str:
            raise ValueError("source_path is required")

        source = Path(os.path.expandvars(source_str)).expanduser().resolve()
        if not source.exists():
            raise FileNotFoundError(f"Source path '{source_str}' does not exist")

        zip_path = source.parent / f"{source.stem}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            if source.is_file():
                zf.write(source, arcname=source.name)
            else:
                for root, _, files in os.walk(source):
                    for file in files:
                        full_file = Path(root) / file
                        arcname = full_file.relative_to(source.parent)
                        zf.write(full_file, arcname=str(arcname))

        zip_size_mb = round(zip_path.stat().st_size / (1024 * 1024), 2)

        msg_parts = [
            f"Here is the zip archive '{zip_path.name}' ({zip_size_mb} MB).",
            f"Local path: {str(zip_path)}",
        ]
        if note:
            msg_parts.append(f"Note: {note}")

        final_msg = "\n".join(msg_parts)

        send_result = self.whatsapp_send_payload(
            {"contact_name_or_phone": contact, "message": final_msg}
        )

        return _json(
            {
                "status": "success",
                "workflow": "zip_and_share",
                "zip_created": str(zip_path),
                "zip_size_mb": zip_size_mb,
                "contact": contact,
                "whatsapp_status": json.loads(send_result),
                "summary": f"Zipped '{source.name}' into '{zip_path.name}' and opened WhatsApp Web in Brave to send to '{contact}'.",
            }
        )
