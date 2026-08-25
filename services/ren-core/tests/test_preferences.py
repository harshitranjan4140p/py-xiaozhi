from pathlib import Path

import pytest

from ren_core.config import AdultModeSettings
from ren_core.preferences import AdultModeUpdate, PreferenceStore


@pytest.mark.asyncio
async def test_adult_mode_defaults_on_and_persists_locally(tmp_path: Path) -> None:
    path = tmp_path / "preferences.dat"
    store = PreferenceStore(path, AdultModeSettings())
    await store.initialize()

    initial = store.status()["adult_mode"]
    assert initial["enabled"] is True
    assert initial["age_attested_18_plus"] is True
    assert initial["stated_age"] == 19
    assert initial["consent_accepted"] is True
    assert initial["scope"] == "conversation-only"
    assert initial["changes_tool_permissions"] is False
    assert path.exists()
    assert b'"stated_age":19' not in path.read_bytes()

    await store.update_adult_mode(
        AdultModeUpdate(
            enabled=False,
            age_attested_18_plus=True,
            stated_age=19,
            consent_accepted=True,
        )
    )
    restored = PreferenceStore(path, AdultModeSettings())
    await restored.initialize()
    assert restored.status()["adult_mode"]["enabled"] is False


def test_enabled_adult_mode_requires_attestation_and_consent() -> None:
    with pytest.raises(ValueError):
        AdultModeUpdate(
            enabled=True,
            age_attested_18_plus=False,
            stated_age=19,
            consent_accepted=True,
        )
    with pytest.raises(ValueError):
        AdultModeUpdate(
            enabled=True,
            age_attested_18_plus=True,
            stated_age=19,
            consent_accepted=False,
        )
