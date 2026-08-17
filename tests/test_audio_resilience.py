"""Tests for AudioPipelineWatchdog, Audio Health Monitoring, and Resilience."""

import time
import pytest

from src.audio_codecs.watchdog import AudioPipelineWatchdog, AudioHealthReport
from src.audio_codecs.audio_codec import AudioCodec


def test_watchdog_frame_recording():
    watchdog = AudioPipelineWatchdog(stall_timeout_s=2.0)
    
    # Record frames
    watchdog.record_input_frame(960)
    watchdog.record_output_frame(960)

    report = watchdog.check_health()
    assert report.healthy is True
    assert report.input_active is True
    assert report.output_active is True
    assert report.consecutive_errors == 0


def test_watchdog_error_recovery_trigger():
    recovery_called = []

    def on_recovery():
        recovery_called.append(True)

    watchdog = AudioPipelineWatchdog(
        stall_timeout_s=2.0,
        max_consecutive_errors=3,
        recovery_hook=on_recovery,
    )

    # 1st error
    assert watchdog.record_audio_error("Device buffer underrun") is False
    assert len(recovery_called) == 0

    # 2nd error
    assert watchdog.record_audio_error("WASAPI glitch") is False
    assert len(recovery_called) == 0

    # 3rd error: threshold reached, triggers recovery hook
    assert watchdog.record_audio_error("PortAudio stream dead") is True
    assert len(recovery_called) == 1


def test_watchdog_stall_detection():
    watchdog = AudioPipelineWatchdog(stall_timeout_s=0.1)
    
    # Let time pass beyond stall timeout
    watchdog._last_input_ts = time.time() - 1.0
    watchdog._last_output_ts = time.time() - 1.0

    report = watchdog.check_health()
    assert report.healthy is False
    assert report.input_active is False
    assert report.output_active is False
    assert "DEGRADED" in report.status_summary


def test_audio_codec_has_watchdog():
    from src.utils.config_manager import initialize_config
    initialize_config()
    codec = AudioCodec()
    assert hasattr(codec, "watchdog")
    assert isinstance(codec.watchdog, AudioPipelineWatchdog)
    assert codec.watchdog.check_health().healthy is True
