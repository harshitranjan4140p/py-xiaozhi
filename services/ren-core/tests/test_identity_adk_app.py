from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ren_core.adk_runtime import AdkRuntime
from ren_core.app import create_app
from ren_core.config import Settings
from ren_core.models import AgentRole, JobRecord
from ren_core.xiaozhi.identity import IdentityStore


def test_four_roles_have_distinct_protected_identities(tmp_path: Path) -> None:
    store = IdentityStore(tmp_path)
    presence = store.get_or_create(AgentRole.PRESENCE)
    operator = store.get_or_create(AgentRole.OPERATOR)
    memory = store.get_or_create(AgentRole.MEMORY)
    research = store.get_or_create(AgentRole.RESEARCH)
    assert len({presence.device_id, operator.device_id, memory.device_id, research.device_id}) == 4
    assert len({presence.client_id, operator.client_id, memory.client_id, research.client_id}) == 4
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
        assert set(body["agents"]) == {"presence", "operator", "memory", "research"}
        assert body["experience"]["adult_mode"]["enabled"] is True
        assert body["experience"]["adult_mode"]["stated_age"] == 19
        research = client.get("/api/v1/research/status")
        assert research.status_code == 200
        assert research.json()["topics"] == 2
        topics = client.get("/api/v1/research/topics")
        assert len(topics.json()) == 2
        mcp = client.get("/api/v1/mcp/health")
        assert mcp.status_code == 200
        assert mcp.json()["contract_healthy"] is True
        assert set(mcp.json()["roles"]) == {
            "presence", "operator", "memory", "research"
        }


def test_adult_mode_api_is_local_and_conversation_only(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    with TestClient(create_app(settings)) as client:
        current = client.get("/api/v1/preferences")
        assert current.status_code == 200
        assert current.json()["adult_mode"]["scope"] == "conversation-only"

        updated = client.put(
            "/api/v1/preferences/adult-mode",
            json={
                "enabled": False,
                "age_attested_18_plus": True,
                "stated_age": 19,
                "consent_accepted": True,
            },
        )
        assert updated.status_code == 200
        assert updated.json()["adult_mode"]["enabled"] is False
        assert updated.json()["adult_mode"]["changes_tool_permissions"] is False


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


def test_paused_core_is_reactivated_for_a_new_shell(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        before = client.get("/health")
        assert before.json()["runtime"]["active"] is True

        stopped = client.post("/api/v1/runtime/prepare-shutdown")
        assert stopped.status_code == 200
        assert client.get("/health").json()["runtime"]["active"] is False
        assert app.state.runtime.tools.github._client.is_closed is False
        assert app.state.runtime.integrations.whatsapp._client.is_closed is False

        resumed = client.post("/api/v1/runtime/ensure-active")
        assert resumed.status_code == 200
        assert resumed.json() == {
            "active": True,
            "reactivated": True,
            "errors": [],
        }
        assert client.get("/health").json()["runtime"]["active"] is True

        # A subsequent Shell launch is an idempotent no-op, not a second set
        # of background workers.
        again = client.post("/api/v1/runtime/ensure-active")
        assert again.status_code == 200
        assert again.json()["reactivated"] is False

    assert app.state.runtime.tools.github._client.is_closed is True
    assert app.state.runtime.integrations.whatsapp._client.is_closed is True
