from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ren_core.adk_runtime import AdkRuntime
from ren_core.app import create_app
from ren_core.config import Settings
from ren_core.models import AgentRole, JobRecord
from ren_core.xiaozhi.identity import IdentityStore


def test_two_roles_have_distinct_protected_identities(tmp_path: Path) -> None:
    store = IdentityStore(tmp_path)
    presence = store.get_or_create(AgentRole.PRESENCE)
    operator = store.get_or_create(AgentRole.OPERATOR)
    assert presence.device_id != operator.device_id
    assert presence.client_id != operator.client_id
    raw = (tmp_path / "presence.identity").read_bytes()
    assert presence.hmac_key.encode() not in raw
    assert store.get_or_create(AgentRole.PRESENCE) == presence


@pytest.mark.asyncio
async def test_adk_external_workflow_dispatches_once() -> None:
    runtime = AdkRuntime()
    calls: list[str] = []

    async def dispatch(job: JobRecord) -> bool:
        calls.append(job.id)
        return True

    job = JobRecord(goal="Background research")
    assert await runtime.dispatch_external(job, dispatch)
    assert calls == [job.id]


def test_health_endpoint_without_external_pairing(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with TestClient(create_app(settings)) as client:
        response = client.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert set(body["agents"]) == {"presence", "operator"}


def test_prepare_shutdown_is_idempotent(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with TestClient(create_app(settings)) as client:
        first = client.post("/api/v1/runtime/prepare-shutdown")
        second = client.post("/api/v1/runtime/prepare-shutdown")

        assert first.status_code == 200
        assert first.json()["prepared"] is True
        assert first.json()["already_prepared"] is False
        assert second.status_code == 200
        assert second.json()["already_prepared"] is True
