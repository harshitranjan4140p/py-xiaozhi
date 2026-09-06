import json
from pathlib import Path

import pytest

from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.jobs import JobDirector
from ren_core.models import JobCreate, JobState
from ren_core.workspace import WorkspaceService


@pytest.mark.asyncio
async def test_workspace_receipt_survives_disconnect_and_reclaim(tmp_path: Path) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    try:
        job = await director.create(JobCreate(goal="Create a report and verify it"))
        await director.transition(job.id, JobState.RUNNING, "Dispatched")
        await director._event(job.id, "operator_dispatch_started", {})
        await director.claim_next()
        workspace = WorkspaceService(tmp_path / "workspace")
        result = await workspace.write_text("report.txt", "Private report contents")
        await director.record_tool_checkpoint(job.id, "ren.workspace.write", result)
        await director.operator_disconnected()
        await director.transition(job.id, JobState.RUNNING, "Reconnected")
        await director._event(job.id, "operator_dispatch_started", {})
        reclaimed = await director.claim_next()
        checkpoints = [event for event in reclaimed["events"]
                       if event["type"] == "operator_tool_checkpoint"]
        assert len(checkpoints) == 1
        receipt = json.loads(checkpoints[0]["payload"]["result_json"])
        assert receipt["path"] == "report.txt"
        assert receipt["verification_required"] is True
        assert "Private report contents" not in json.dumps(checkpoints)
        assert "absolute_path" not in receipt
        assert (await workspace.read_text(receipt["path"]))["text"] == "Private report contents"
    finally:
        await director.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name", sorted(JobDirector.ACTION_CHECKPOINT_TOOLS))
async def test_action_receipts_exclude_private_and_stale_data(
    tmp_path: Path, tool_name: str,
) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(JobCreate(goal="Continue an interrupted task"))
    await director.record_tool_checkpoint(job.id, tool_name, {
        "ok": True, "path": "report.txt", "url": "https://example.com/?token=secret",
        "title": "Private title", "ref": "stale-ref", "text": "private input",
        "screenshot": "image-bytes", "unexpected": {"secret": "value"},
    })
    context = await director.context(job.id)
    checkpoint = next(event for event in context["events"]
                      if event["type"] == "operator_tool_checkpoint")
    receipt = json.loads(checkpoint["payload"]["result_json"])
    expected = {"ok", "verification_required", "next_step"}
    if tool_name == "ren.workspace.write":
        expected.add("path")
    assert set(receipt) == expected
    assert receipt["verification_required"] is True
    assert checkpoint["payload"]["truncated"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("result", [{"ok": False}, {"error": "failed"}, {},
                                       {"ok": True, "error": "partial failure"}])
async def test_failed_actions_do_not_become_success_receipts(tmp_path: Path, result) -> None:
    database = Database(tmp_path / "ren.db")
    await database.initialize()
    director = JobDirector(database, EventHub())
    job = await director.create(JobCreate(goal="Try an action"))
    for tool_name in JobDirector.ACTION_CHECKPOINT_TOOLS:
        await director.record_tool_checkpoint(job.id, tool_name, result)
    await director.record_tool_checkpoint(job.id, "ren.screen.context", {"ok": True})
    context = await director.context(job.id)
    assert not any(event["type"] == "operator_tool_checkpoint" for event in context["events"])
