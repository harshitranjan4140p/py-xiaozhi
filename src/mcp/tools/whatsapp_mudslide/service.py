"""Headless WhatsApp Service powered by Mudslide CLI (Multi-Device Protocol).

Provides 100% reliable, zero-GUI background WhatsApp messaging, file dispatch, and contact management
using WhatsApp's official multi-device companion protocol.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from src.logging import get_logger
from src.memory.memory_manager import MemoryManager
from .contact_matcher import ContactMatcher
from .inbound_service import WhatsAppInboundService

logger = get_logger()


def _json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


class MudslideWhatsAppService:
    """Service to interact with Mudslide CLI for headless WhatsApp automation."""

    def __init__(self) -> None:
        self.executable = self._find_mudslide_path()
        self.mem_manager = MemoryManager.get_instance()
        self.matcher = ContactMatcher()
        self.inbound = WhatsAppInboundService()

    @staticmethod
    def _find_mudslide_path() -> str:
        """Find the mudslide binary on Windows or Linux."""
        found = shutil.which("mudslide") or shutil.which("mudslide.cmd")
        if found:
            return found

        candidates = [
            os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\OpenJS.NodeJS.LTS_Microsoft.Winget.Source_8wekyb3d8bbwe\node-v24.18.0-win-x64\mudslide.CMD"),
            os.path.expandvars(r"%APPDATA%\npm\mudslide.cmd"),
            "mudslide",
        ]
        for c in candidates:
            if os.path.exists(c):
                return c
        return "mudslide"

    def is_logged_in(self) -> bool:
        """Check if Mudslide has an active WhatsApp session."""
        try:
            res = subprocess.run(
                [self.executable, "me"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                shell=True,
            )
            out = res.stdout or ""
            return res.returncode == 0 and ("Current user:" in out or "@s.whatsapp.net" in out or "Logged in as" in out)
        except Exception:
            return False

    def launch_login_prompt(self, _args: dict[str, Any] | None = None) -> str:
        """Launch an interactive terminal window with the WhatsApp QR code for 1-time pairing."""
        try:
            # Launch in separate visible CMD window on Windows
            subprocess.Popen(["cmd.exe", "/c", "start", "cmd.exe", "/k", f'"{self.executable}" login'])
            return _json({
                "status": "prompt_opened",
                "message": "Opened WhatsApp QR code terminal. Open WhatsApp on your phone -> Linked Devices -> Link a Device, and scan the QR code.",
            })
        except Exception as e:
            return _json({"status": "error", "message": f"Failed to launch QR login: {e}"})

    def get_status_payload(self, _args: dict[str, Any] | None = None) -> str:
        """Get current WhatsApp link status."""
        try:
            res = subprocess.run(
                [self.executable, "me"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                shell=True,
            )
            if res.returncode == 0 and res.stdout:
                return _json({
                    "status": "connected",
                    "details": res.stdout.strip(),
                    "logged_in": True,
                })
            return _json({
                "status": "not_linked",
                "logged_in": False,
                "message": "WhatsApp is not linked yet. Run 'self.whatsapp.login' or double click linkWhatsApp.bat to scan QR code.",
            })
        except Exception as e:
            return _json({"status": "error", "message": str(e), "logged_in": False})

    def send_message_payload(self, args: dict[str, Any]) -> str:
        """Send a WhatsApp text message silently in the background."""
        recipient = str(args.get("recipient") or args.get("contact") or "").strip()
        message = str(args.get("message") or "").strip()

        if not recipient:
            return _json({"status": "error", "message": "Recipient or contact name is required"})
        if not message:
            return _json({"status": "error", "message": "Message body is required"})

        target_res = self.matcher.resolve_contact(recipient)
        target = target_res.get("target", "me")
        matched_name = target_res.get("name", recipient)

        logger.info("Mudslide sending message to target '%s' (%s)...", target, matched_name)
        try:
            res = subprocess.run(
                [self.executable, "send", target, message],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                shell=True,
            )
            if res.returncode == 0:
                logger.info("Mudslide successfully delivered message to %s", target)
                return _json({
                    "status": "success",
                    "action": "sent_whatsapp_message",
                    "recipient": matched_name,
                    "target_phone": target,
                    "message": message,
                    "output": (res.stdout or "").strip(),
                })
            else:
                err_text = res.stderr or res.stdout or "unknown error"
                logger.warning("Mudslide delivery failed: %s", err_text)
                return _json({
                    "status": "error",
                    "message": f"WhatsApp delivery failed: {err_text.strip()}",
                    "help": "Make sure you have scanned the QR code via 'self.whatsapp.login' or linkWhatsApp.bat.",
                })
        except Exception as e:
            logger.error("Mudslide execution error: %s", e)
            return _json({"status": "error", "message": str(e)})

    def send_screenshot_payload(self, args: dict[str, Any]) -> str:
        """Capture the user's primary screen and send it as a WhatsApp image in the background."""
        recipient = str(args.get("recipient") or args.get("contact") or "me").strip()
        caption = str(args.get("caption") or "Here is the screenshot from my screen.").strip()

        target_res = self.matcher.resolve_contact(recipient)
        target = target_res.get("target", "me")
        matched_name = target_res.get("name", recipient)

        # 1. Capture screen using ScreenshotCamera / Win32 GDI
        import tempfile
        from src.mcp.tools.screenshot.screenshot_camera import ScreenshotCamera
        temp_img = os.path.join(tempfile.gettempdir(), f"ren_screen_{os.getpid()}.jpg")

        try:
            cam = ScreenshotCamera()
            img_bytes = cam.capture()
            if not img_bytes:
                return _json({"status": "error", "message": "Failed to capture desktop screenshot"})
            with open(temp_img, "wb") as f:
                f.write(img_bytes)

            # 2. Dispatch via Mudslide send-image
            cmd = [self.executable, "send-image", target, temp_img, "--caption", caption]
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=40,
                shell=True,
            )
            if res.returncode == 0:
                logger.info("Mudslide successfully delivered screenshot to %s", matched_name)
                return _json({
                    "status": "success",
                    "action": "sent_whatsapp_screenshot",
                    "recipient": matched_name,
                    "target_phone": target,
                    "caption": caption,
                })
            return _json({"status": "error", "message": (res.stderr or res.stdout or "").strip()})
        except Exception as e:
            return _json({"status": "error", "message": str(e)})
        finally:
            try:
                if os.path.exists(temp_img):
                    os.remove(temp_img)
            except Exception:
                pass

    def send_link_payload(self, args: dict[str, Any]) -> str:
        """Send a formatted link / URL with preview text to a WhatsApp contact."""
        recipient = str(args.get("recipient") or args.get("contact") or "me").strip()
        url = str(args.get("url") or args.get("link") or "").strip()
        caption = str(args.get("caption") or args.get("description") or "").strip()

        if not url:
            return _json({"status": "error", "message": "Link URL is required"})

        full_message = f"{caption}\n🔗 {url}" if caption else f"🔗 {url}"
        return self.send_message_payload({"recipient": recipient, "message": full_message})

    def send_file_payload(self, args: dict[str, Any]) -> str:
        """Send a document or image file via WhatsApp in the background."""
        recipient = str(args.get("recipient") or args.get("contact") or "").strip()
        file_path = str(args.get("file_path") or "").strip()
        caption = str(args.get("caption") or "").strip()

        target_res = self.matcher.resolve_contact(recipient)
        target = target_res.get("target", "me")
        matched_name = target_res.get("name", recipient)

        path_obj = Path(file_path)
        if not path_obj.exists():
            return _json({"status": "error", "message": f"File not found: {file_path}"})

        cmd = [self.executable, "send-file", target, str(path_obj)]
        if caption:
            cmd.extend(["--caption", caption])

        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=40,
                shell=True,
            )
            if res.returncode == 0:
                return _json({
                    "status": "success",
                    "action": "sent_whatsapp_file",
                    "recipient": matched_name,
                    "file": str(path_obj),
                })
            return _json({"status": "error", "message": (res.stderr or res.stdout or "").strip()})
        except Exception as e:
            return _json({"status": "error", "message": str(e)})

    def send_voice_note_payload(self, args: dict[str, Any]) -> str:
        """Synthesize a spoken voice note and send it as a native WhatsApp audio message."""
        recipient = str(args.get("recipient") or args.get("contact") or "").strip()
        text = str(args.get("text") or args.get("message") or "").strip()

        if not recipient:
            return _json({"status": "error", "message": "Recipient is required"})
        if not text:
            return _json({"status": "error", "message": "Voice note text is required"})

        target_res = self.matcher.resolve_contact(recipient)
        target = target_res.get("target", "me")
        matched_name = target_res.get("name", recipient)

        # 1. Synthesize audio file via Windows SAPI and convert to MP3
        import tempfile
        temp_wav = os.path.join(tempfile.gettempdir(), f"ren_voicenote_{os.getpid()}.wav")
        temp_mp3 = os.path.join(tempfile.gettempdir(), f"ren_voicenote_{os.getpid()}.mp3")
        audio_path = temp_wav
        try:
            import win32com.client
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            filestream = win32com.client.Dispatch("SAPI.SpFileStream")
            filestream.Open(temp_wav, 3, False)
            speaker.AudioOutputStream = filestream
            speaker.Speak(text)
            filestream.Close()

            # Convert to standard MP3 for native WhatsApp audio player compatibility
            subprocess.run(
                ["ffmpeg", "-y", "-i", temp_wav, "-codec:a", "libmp3lame", "-qscale:a", "2", temp_mp3],
                capture_output=True,
                check=True,
            )
            if os.path.exists(temp_mp3):
                audio_path = temp_mp3
        except Exception as synth_err:
            logger.warning("Voice note MP3 synthesis fallback: %s", synth_err)
            audio_path = temp_wav

        # 2. Dispatch as audio message via Mudslide
        cmd = [self.executable, "send-file", target, audio_path, "--type", "audio"]
        try:
            res = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
                shell=True,
            )
            if res.returncode == 0:
                logger.info("Mudslide successfully delivered voice note to %s", matched_name)
                return _json({
                    "status": "success",
                    "action": "sent_whatsapp_voice_note",
                    "recipient": matched_name,
                    "target_phone": target,
                    "spoken_text": text,
                    "note": f"Spoken voice note delivered to {matched_name} on WhatsApp.",
                })
            return _json({"status": "error", "message": (res.stderr or res.stdout or "").strip()})
        except Exception as e:
            return _json({"status": "error", "message": str(e)})
        finally:
            for p in (temp_wav, temp_mp3):
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except Exception:
                    pass
