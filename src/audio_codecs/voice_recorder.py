"""Voice Note Audio Recorder for capturing authentic Ren AI TTS stream."""

from __future__ import annotations

import io
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from src.constants.constants import AudioConfig
from src.logging import get_logger

logger = get_logger()


class VoiceNoteAudioRecorder:
    """Singleton recorder that captures exact PCM audio frames streamed from XiaoZhi cloud TTS."""

    _instance: VoiceNoteAudioRecorder | None = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._recording = False
        self._chunks: list[np.ndarray] = []
        self._sample_rate = AudioConfig.OUTPUT_SAMPLE_RATE
        self._last_chunk_time = 0.0

    @classmethod
    def get_instance(cls) -> VoiceNoteAudioRecorder:
        with cls._lock:
            if cls._instance is None:
                cls._instance = VoiceNoteAudioRecorder()
            return cls._instance

    def start_recording(self) -> None:
        """Start capturing incoming TTS audio frames."""
        with self._lock:
            self._recording = True
            self._chunks.clear()
            self._last_chunk_time = time.time()
            logger.info("🎙️ VoiceNoteAudioRecorder started capturing authentic Ren TTS stream")

    def stop_recording(self) -> None:
        """Stop capturing audio frames."""
        with self._lock:
            self._recording = False
            logger.info("🎙️ VoiceNoteAudioRecorder stopped (captured %d chunks)", len(self._chunks))

    def on_tts_pcm_frame(self, pcm_float32: np.ndarray) -> None:
        """Hook called by AudioCodec whenever an authentic TTS PCM frame is decoded."""
        if not self._recording:
            return
        with self._lock:
            self._chunks.append(pcm_float32.copy())
            self._last_chunk_time = time.time()

    def has_recorded_audio(self) -> bool:
        with self._lock:
            return len(self._chunks) > 0

    def export_mp3(self, target_path: str | None = None) -> str | None:
        """Export the captured authentic XiaoZhi TTS stream to a standard MP3 audio file."""
        with self._lock:
            if not self._chunks:
                logger.warning("No TTS audio chunks captured to export")
                return None
            full_audio = np.concatenate(self._chunks, axis=0)

        out_path = target_path or os.path.join(
            tempfile.gettempdir(), f"ren_authentic_voicenote_{os.getpid()}_{int(time.time()*1000)}.mp3"
        )
        temp_wav = os.path.join(
            tempfile.gettempdir(), f"ren_authentic_voicenote_{os.getpid()}_{int(time.time()*1000)}.wav"
        )

        try:
            # 1. Convert float32 to int16 WAV
            int16_data = (np.clip(full_audio, -1.0, 1.0) * 32767).astype(np.int16)
            import wave
            with wave.open(temp_wav, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(self._sample_rate)
                wf.writeframes(int16_data.tobytes())

            # 2. Convert WAV to MP3 using ffmpeg or direct pydub/scipy
            import subprocess
            res = subprocess.run(
                ["ffmpeg", "-y", "-i", temp_wav, "-codec:a", "libmp3lame", "-qscale:a", "2", out_path],
                capture_output=True,
                check=False,
            )
            if res.returncode == 0 and os.path.exists(out_path) and os.path.getsize(out_path) > 100:
                logger.info("Successfully exported authentic Ren voice note MP3: %s (%d bytes)", out_path, os.path.getsize(out_path))
                return out_path
            elif os.path.exists(temp_wav):
                # If ffmpeg not available, return WAV (Mudslide send-file supports WAV/MP3)
                return temp_wav
            return None
        except Exception as e:
            logger.error("Failed to export authentic voice note MP3: %s", e)
            return None
        finally:
            try:
                if os.path.exists(temp_wav) and out_path != temp_wav and os.path.exists(out_path):
                    os.remove(temp_wav)
            except Exception:
                pass
