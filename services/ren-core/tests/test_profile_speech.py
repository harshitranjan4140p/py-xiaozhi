from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ren_core.ambient import AmbientObserver
from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.profile import UserProfileService
from ren_core.speech_quality import evaluate_corpus, word_error_rate


@pytest.mark.asyncio
async def test_profile_is_confirmed_versioned_and_normalizes_vocabulary(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    profile = UserProfileService(db)

    with pytest.raises(PermissionError):
        await profile.set("profile", "name", "Aman", confirmed=False)

    first = await profile.set(
        "vocabulary", "place.guwahati", "Guwahati",
        aliases=["guwahati city", "goo-ah-hatty"], confirmed=True,
    )
    second = await profile.set(
        "vocabulary", "place.guwahati", "Guwahati",
        aliases=["goo ah ha tea"], confirmed=True,
    )
    normalized, applied = await profile.normalize_transcript("Ren, weather in goo ah ha tea")

    assert first["version"] == 1
    assert second["version"] == 2
    assert normalized == "Ren, weather in Guwahati"
    assert applied == ["goo ah ha tea"]
    revisions = await db.fetch_all("SELECT * FROM user_profile_revisions")
    assert [row["action"] for row in revisions] == ["create", "replace"]


@pytest.mark.asyncio
async def test_speech_metrics_store_no_audio_or_transcripts(tmp_path: Path) -> None:
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    profile = UserProfileService(db)
    await profile.record_speech_metric({
        "accepted": True, "provider": "test", "language": "hi-IN+en-IN",
        "confidence": 0.91, "latency_ms": 240, "normalized": True,
        "wake_variant": "ren",
    })

    diagnostics = await profile.speech_diagnostics()

    assert diagnostics["turns"] == 1
    assert diagnostics["accepted"] == 1
    assert diagnostics["retains_raw_audio"] is False
    assert diagnostics["retains_transcripts"] is False


def test_word_error_rate_is_language_agnostic() -> None:
    assert word_error_rate("Ren मौसम बताओ", "Ren मौसम बताओ")["wer"] == 0
    report = evaluate_corpus([
        {"reference": "Ren open Unity", "hypothesis": "rain open unity", "language": "en-IN"},
        {"reference": "रेन मौसम बताओ", "hypothesis": "रेन मौसम बताओ", "language": "hi-IN"},
    ])
    assert report["samples"] == 2
    assert report["by_language"]["hi-IN"]["wer"] == 0


class FakeProactive:
    def __init__(self) -> None:
        self.signals = []

    async def ingest(self, signal):
        self.signals.append(signal)
        return signal.model_dump(mode="json")


@pytest.mark.asyncio
async def test_ambient_error_signal_is_redacted_and_sensitive_context_is_ignored() -> None:
    events = EventHub()
    now = datetime.now(UTC)
    events._desktop_activity.append({
        "observed_at": now.isoformat(), "started_at": (now - timedelta(seconds=60)).isoformat(),
        "process": "devenv.exe", "process_id": 1, "window": "Build failed: secret project",
        "focus": {}, "cursor": {"x": 0, "y": 0},
    })
    events._clients[1] = type("Client", (), {"can_execute_tools": True})()
    proactive = FakeProactive()
    observer = AmbientObserver(events, proactive)

    result = await observer.observe_once()

    assert result is not None
    assert result["evidence"]["redacted"] is True
    assert "secret project" not in result["summary"]

    events._desktop_activity[-1]["window"] = "Bitwarden password error"
    assert await observer.observe_once() is None
