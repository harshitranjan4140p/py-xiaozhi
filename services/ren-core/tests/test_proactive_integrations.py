from pathlib import Path

import pytest

from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.integrations import IntegrationSecretStore, WhatsAppConnector
from ren_core.jobs import JobDirector
from ren_core.models import MonitorCreate, SignalCreate, SignalSeverity
from ren_core.proactive import ProactiveIntelligenceService


@pytest.mark.asyncio
async def test_default_message_monitor_alerts_and_deduplicates(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = EventHub()
    service = ProactiveIntelligenceService(database, events, JobDirector(database, events))
    await service.start()
    create = SignalCreate(
        source="gmail",
        kind="new-message",
        severity=SignalSeverity.INFO,
        title="Email from alex@example.com: Build update",
        summary="The build is ready.",
        entity_keys=["alex@example.com", "example.com"],
        dedup_key="gmail:test:42",
    )
    first = await service.ingest(create)
    second = await service.ingest(create)
    assert first["id"] == second["id"]
    alerts = await service.list_alerts()
    assert len(alerts) == 1
    assert "New Gmail messages" in alerts[0]["title"]
    await service.stop()


@pytest.mark.asyncio
async def test_cross_source_fusion_and_monitor_crud(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    events = EventHub()
    service = ProactiveIntelligenceService(database, events, JobDirector(database, events))
    await service.start()
    monitor = await service.create_monitor(
        MonitorCreate(
            name="Project Atlas escalation",
            sources=["gmail"],
            keywords=["atlas"],
            minimum_severity=SignalSeverity.LOW,
        )
    )
    assert monitor["enabled"] is True
    await service.ingest(
        SignalCreate(
            source="gmail",
            kind="project-update",
            severity=SignalSeverity.MEDIUM,
            title="Atlas delayed",
            entity_keys=["project-atlas"],
            dedup_key="atlas-email",
        )
    )
    await service.ingest(
        SignalCreate(
            source="whatsapp",
            kind="project-update",
            severity=SignalSeverity.MEDIUM,
            title="Atlas supplier update",
            entity_keys=["project-atlas"],
            dedup_key="atlas-wa",
        )
    )
    correlations = await service.correlate()
    cluster = next(item for item in correlations["clusters"] if item["entity"] == "project-atlas")
    assert cluster["cross_source"] is True
    assert {"gmail", "whatsapp"} <= set(cluster["sources"])
    assert await service.delete_monitor(monitor["id"])
    await service.stop()


@pytest.mark.asyncio
async def test_useful_desktop_signal_reaches_speech_policy_without_persisting_score(
    tmp_path: Path,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    callbacks: list[dict] = []

    async def capture(alert: dict) -> None:
        callbacks.append(alert)

    events = EventHub()
    service = ProactiveIntelligenceService(
        database, events, JobDirector(database, events), alert_callback=capture
    )
    await service.ingest(
        SignalCreate(
            source="desktop",
            kind="stalled-download-context",
            severity=SignalSeverity.MEDIUM,
            title="A download may be stalled",
            summary="A non-sensitive download has remained active.",
            evidence={"redacted": True, "usefulness_score": 0.84},
            dedup_key="desktop:stalled-download:test",
        )
    )

    assert callbacks[0]["speech_score"] == pytest.approx(0.84)
    persisted = (await service.list_alerts())[0]
    assert "speech_score" not in persisted


def test_simulation_is_deterministic_and_labels_assumptions() -> None:
    scenarios = [
        {"name": "release succeeds", "probability": 0.7, "impact": 10},
        {"name": "incident", "probability": 0.1, "impact": -30},
    ]
    first = ProactiveIntelligenceService.simulate(scenarios, samples=2000, seed=9)
    second = ProactiveIntelligenceService.simulate(scenarios, samples=2000, seed=9)
    assert first == second
    assert first["expected_impact"] == pytest.approx(4)
    assert any("not facts" in value.casefold() for value in first["assumptions"])


@pytest.mark.asyncio
async def test_integration_store_is_protected_and_returns_copy(tmp_path: Path) -> None:
    path = tmp_path / "integrations.dat"
    store = IntegrationSecretStore(path)
    await store.initialize()
    await store.update("gmail", {"email": "ren@example.com", "app_password": "secret-value"})
    assert b"secret-value" not in path.read_bytes()
    value = await store.get("gmail")
    value["app_password"] = "changed"
    assert (await store.get("gmail"))["app_password"] == "secret-value"


def test_whatsapp_sidecar_url_must_be_loopback() -> None:
    assert WhatsAppConnector._validate_base_url("http://127.0.0.1:8771") == "http://127.0.0.1:8771"
    with pytest.raises(ValueError):
        WhatsAppConnector._validate_base_url("https://example.com")
