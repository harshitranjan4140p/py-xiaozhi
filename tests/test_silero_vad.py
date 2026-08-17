"""Tests for Silero VAD v5 Fast On-Device Voice Activity Detection."""

import numpy as np
import pytest

from src.audio_processing.silero_vad import SileroVAD, VAD_FRAME_SIZE, SAMPLE_RATE


def test_vad_silence_detection():
    vad = SileroVAD()
    
    # Process 10 chunks of pure silence
    silence_chunk = np.zeros(VAD_FRAME_SIZE, dtype=np.float32)
    for _ in range(10):
        state = vad.process_chunk(silence_chunk)
    
    assert state.is_speech is False
    assert state.probability < 0.2


def test_vad_speech_start_and_end_transitions():
    started_events = []
    ended_events = []

    vad = SileroVAD(
        min_speech_duration_ms=64.0,   # ~2 frames
        min_silence_duration_ms=96.0,  # ~3 frames
        on_speech_start=lambda: started_events.append(True),
        on_speech_end=lambda: ended_events.append(True),
    )

    # 1. Feed baseline silence
    silence = np.zeros(VAD_FRAME_SIZE, dtype=np.float32)
    for _ in range(10):
        vad.process_chunk(silence)
    assert len(started_events) == 0

    # 2. Feed strong simulated speech (sine wave + noise)
    t = np.linspace(0, 0.032, VAD_FRAME_SIZE)
    speech = (0.5 * np.sin(2 * np.pi * 300 * t)).astype(np.float32)
    for _ in range(5):
        state = vad.process_chunk(speech)

    assert len(started_events) >= 1
    assert state.is_speech is True
    assert state.probability >= 0.5

    # 3. Feed silence to trigger speech end
    for _ in range(10):
        state = vad.process_chunk(silence)

    assert len(ended_events) >= 1
    assert state.is_speech is False
