"""Headless WhatsApp Service powered by Mudslide CLI (Multi-Device Protocol).

Provides 100% reliable, zero-GUI background WhatsApp messaging, file dispatch, and contact management
using WhatsApp's official multi-device companion protocol with neural voice synthesis and screenshot delivery.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import subprocess
import tempfile
import time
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

    def _run_mudslide(self, args: list[str], timeout: float = 40.0) -> subprocess.CompletedProcess:
        """Run Mudslide CLI safely on Windows with UTF-8 encoding and proper error isolation."""
        cmd = [self.executable] + args
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            shell=True,
        )

    def is_logged_in(self) -> bool:
        """Check if Mudslide has an active WhatsApp session."""
        try:
            res = self._run_mudslide(["me"], timeout=10)
            out = res.stdout or ""
            return res.returncode == 0 and ("Current user:" in out or "@s.whatsapp.net" in out or "Logged in as" in out)
        except Exception:
            return False

    def launch_login_prompt(self, _args: dict[str, Any] | None = None) -> str:
        """Launch an interactive terminal window with the WhatsApp QR code for 1-time pairing."""
        try:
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
            res = self._run_mudslide(["me"], timeout=10)
            if res.returncode == 0 and res.stdout:
                return _json({
                    "status": "connected",
                    "details": res.stdout.strip(),
                    "logged_in": True,
                })
            return _json({
                "status": "not_linked",
                "message": "WhatsApp is not linked. Call 'self.whatsapp.login' or run linkWhatsApp.bat to scan QR code.",
                "logged_in": False,
            })
        except Exception as e:
            return _json({"status": "error", "message": str(e), "logged_in": False})

    def send_message_payload(self, args: dict[str, Any]) -> str:
        """Send a WhatsApp text message."""
        recipient = str(args.get("recipient") or args.get("contact") or "").strip()
        message = str(args.get("message") or args.get("text") or "").strip()

        if not recipient:
            return _json({"status": "error", "message": "Recipient name or phone number is required"})
        if not message:
            return _json({"status": "error", "message": "Message text is required"})

        target_res = self.matcher.resolve_contact(recipient)
        target = target_res.get("target", "me")
        matched_name = target_res.get("name", recipient)

        try:
            res = self._run_mudslide(["send", target, message], timeout=30)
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
        """Capture the user's desktop screen and send it as a WhatsApp image in the background."""
        recipient = str(args.get("recipient") or args.get("contact") or "me").strip()
        caption = str(args.get("caption") or "Here is the screenshot from my screen.").strip()

        target_res = self.matcher.resolve_contact(recipient)
        target = target_res.get("target", "me")
        matched_name = target_res.get("name", recipient)

        temp_img = os.path.join(tempfile.gettempdir(), f"ren_screen_{os.getpid()}_{int(time.time()*1000)}.jpg")

        try:
            # 1. Capture screen using ScreenshotCamera or PIL ImageGrab fallback
            raw_bytes: bytes | None = None
            try:
                from src.mcp.tools.screenshot.screenshot_camera import ScreenshotCamera
                cam = ScreenshotCamera()
                if cam.capture():
                    jpeg_info = cam.get_jpeg_data()
                    if isinstance(jpeg_info, dict) and jpeg_info.get("buf"):
                        raw_bytes = jpeg_info["buf"]
            except Exception as cam_err:
                logger.debug("ScreenshotCamera fallback notice: %s", cam_err)

            if not raw_bytes:
                try:
                    import PIL.ImageGrab
                    screenshot = PIL.ImageGrab.grab(all_screens=True)
                    if screenshot.mode in ("RGBA", "P"):
                        screenshot = screenshot.convert("RGB")
                    buf = io.BytesIO()
                    screenshot.save(buf, format="JPEG", quality=85)
                    raw_bytes = buf.getvalue()
                except Exception as pil_err:
                    logger.error("PIL ImageGrab capture failed: %s", pil_err)

            if not raw_bytes:
                return _json({"status": "error", "message": "Failed to capture desktop screenshot"})

            with open(temp_img, "wb") as f:
                f.write(raw_bytes)

            # 2. Dispatch via Mudslide send-image
            res = self._run_mudslide(["send-image", target, temp_img, "--caption", caption], timeout=45)
            if res.returncode == 0:
                logger.info("Mudslide successfully delivered screenshot to %s", matched_name)
                return _json({
                    "status": "success",
                    "action": "sent_whatsapp_screenshot",
                    "recipient": matched_name,
                    "target_phone": target,
                    "caption": caption,
                })
            err_text = (res.stderr or res.stdout or "unknown error").strip()
            return _json({"status": "error", "message": f"WhatsApp screenshot delivery failed: {err_text}"})
        except Exception as e:
            return _json({"status": "error", "message": str(e)})
        finally:
            try:
                if os.path.exists(temp_img):
                    os.remove(temp_img)
            except Exception:
                pass

    def send_voice_note_payload(self, args: dict[str, Any]) -> str:
        """Synthesize a high-quality spoken voice note in Ren's neural voice and send it as native WhatsApp audio."""
        recipient = str(args.get("recipient") or args.get("contact") or "").strip()
        text = str(args.get("text") or args.get("message") or "").strip()
        voice = str(args.get("voice") or "en-US-AnaNeural").strip()

        if not recipient:
            return _json({"status": "error", "message": "Recipient is required"})
        if not text:
            return _json({"status": "error", "message": "Voice note text is required"})

        target_res = self.matcher.resolve_contact(recipient)
        target = target_res.get("target", "me")
        matched_name = target_res.get("name", recipient)

        temp_mp3 = os.path.join(tempfile.gettempdir(), f"ren_voicenote_{os.getpid()}_{int(time.time()*1000)}.mp3")
        temp_wav = os.path.join(tempfile.gettempdir(), f"ren_voicenote_{os.getpid()}_{int(time.time()*1000)}.wav")
        audio_path = temp_mp3

        try:
            # 1. First check if an authentic XiaoZhi TTS stream was captured
            synthesized = False
            try:
                from src.audio_codecs.voice_recorder import VoiceNoteAudioRecorder
                recorder = VoiceNoteAudioRecorder.get_instance()
                if recorder.has_recorded_audio():
                    exported = recorder.export_mp3(temp_mp3)
                    if exported and os.path.exists(exported) and os.path.getsize(exported) > 100:
                        synthesized = True
                        audio_path = exported
                        logger.info("Using authentic XiaoZhi cloud TTS recorded audio for voice note (%d bytes)", os.path.getsize(exported))
            except Exception as rec_err:
                logger.debug("Voice recorder export notice: %s", rec_err)

            # 2. Synthesize neural audio in Ren's voice using edge-tts if no live stream was recorded
            if not synthesized:
                try:
                    import edge_tts
                    async def _synth():
                        comm = edge_tts.Communicate(text, voice)
                        await comm.save(temp_mp3)
                    asyncio.run(_synth())
                    if os.path.exists(temp_mp3) and os.path.getsize(temp_mp3) > 100:
                        synthesized = True
                        audio_path = temp_mp3
                        logger.info("Synthesized high-quality neural voice note in Ren's voice (%s)", voice)
                except Exception as edge_err:
                    logger.warning("edge-tts synthesis notice: %s, falling back to SAPI", edge_err)

            # 3. Fallback to SAPI if offline
            if not synthesized:
                try:
                    import win32com.client
                    speaker = win32com.client.Dispatch("SAPI.SpVoice")
                    filestream = win32com.client.Dispatch("SAPI.SpFileStream")
                    filestream.Open(temp_wav, 3, False)
                    speaker.AudioOutputStream = filestream
                    speaker.Speak(text)
                    filestream.Close()
                    audio_path = temp_wav
                except Exception as sapi_err:
                    logger.error("SAPI voice synthesis failed: %s", sapi_err)

            if not os.path.exists(audio_path):
                return _json({"status": "error", "message": "Failed to synthesize spoken voice note audio"})

            # 2. Dispatch as native audio message via Mudslide
            res = self._run_mudslide(["send-file", target, audio_path, "--type", "audio"], timeout=45)
            if res.returncode == 0:
                logger.info("Mudslide successfully delivered neural voice note to %s", matched_name)
                return _json({
                    "status": "success",
                    "action": "sent_whatsapp_voice_note",
                    "recipient": matched_name,
                    "target_phone": target,
                    "spoken_text": text,
                    "voice": voice,
                    "note": f"Spoken voice note in Ren's voice delivered to {matched_name} on WhatsApp.",
                })
            err_text = (res.stderr or res.stdout or "unknown error").strip()
            return _json({"status": "error", "message": f"Voice note delivery failed: {err_text}"})
        except Exception as e:
            return _json({"status": "error", "message": str(e)})
        finally:
            for p in (temp_mp3, temp_wav):
                try:
                    if os.path.exists(p):
                        os.remove(p)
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

        cmd_args = ["send-file", target, str(path_obj)]
        if caption:
            cmd_args.extend(["--caption", caption])

        try:
            res = self._run_mudslide(cmd_args, timeout=45)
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
