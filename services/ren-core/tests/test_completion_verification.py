import asyncio
import json
from pathlib import Path

import pytest

from ren_core.database import Database
from ren_core.events import EventHub
from ren_core.jobs import InvalidTransition, JobDirector
from ren_core.memory import MemoryStore
from ren_core.models import JobCreate, JobState
from ren_core.verification import parse_success_checks, verify_workspace_checks
from ren_core.workspace import WorkspaceService


@pytest.mark.asyncio
async def test_failed_check_can_be_repaired_and_checked_result_is_learned(tmp_path: Path):
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    director = JobDirector(db, EventHub())
    workspace = WorkspaceService(tmp_path / "workspace")
    job = await director.create(JobCreate(goal="Write the report", success_checks=[{
        "path": "report.txt", "contains": "Required finding",
    }]))
    await director.transition(job.id, JobState.RUNNING)
    verify = lambda checks: verify_workspace_checks(workspace, checks)
    with pytest.raises(ValueError, match="Completion checks failed"):
        await director.complete(job.id, "Done", {"verification": {"status": "passed"}}, verify)
    assert (await director.get(job.id)).state is JobState.RUNNING
    await workspace.write_text("report.txt", "Required finding: experiment succeeded")
    completed = await director.complete(job.id, "Report written", {}, verify)
    assert completed.result["verification"]["status"] == "passed"
    memory = await MemoryStore(db).record_task_outcome(
        job_id=job.id, goal=job.goal, state="completed", result=completed.result,
    )
    assert memory.confirmed
    assert memory.metadata["verification_scope"] == "declared_workspace_checks"
    assert "not the entire workflow" in memory.content
    history = await director.context(job.id)
    verdicts = [event["payload"]["status"] for event in history["events"]
                if event["type"] == "completion_verification"]
    assert verdicts == ["failed", "passed"]


@pytest.mark.asyncio
async def test_unchecked_completion_cannot_forge_verified_memory(tmp_path: Path):
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    director = JobDirector(db, EventHub())
    workspace = WorkspaceService(tmp_path / "workspace")
    job = await director.create(JobCreate(goal="Report an outcome"))
    await director.transition(job.id, JobState.RUNNING)
    spoofed = {"verification": {"status": "passed"}}
    completed = await director.complete(job.id, "Done", spoofed,
                                       lambda checks: verify_workspace_checks(workspace, checks))
    assert completed.result["verification"]["status"] == "unverified"
    memory = await MemoryStore(db).record_task_outcome(
        job_id=job.id, goal=job.goal, state="completed", result=spoofed,
    )
    assert not memory.confirmed
    assert memory.confidence == 0.6


@pytest.mark.asyncio
async def test_concurrent_completions_notify_once_and_preserve_first_result(tmp_path: Path):
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    director = JobDirector(db, EventHub())
    delivered = []
    async def notify(job):
        delivered.append(job)
    director.set_completion_notify(notify)
    job = await director.create(JobCreate(goal="Finish once"))
    await director.transition(job.id, JobState.RUNNING)
    try:
        first, second = await asyncio.gather(
            director.transition(job.id, JobState.COMPLETED, "First", result={"value": 1}),
            director.transition(job.id, JobState.COMPLETED, "Second", result={"value": 2}),
        )
        await asyncio.gather(*list(director._notification_tasks))
        assert first.result == second.result == {"value": 1}
        assert len(delivered) == 1
        await director.set_progress(job.id, "Late progress must not overwrite completion")
        assert (await director.get(job.id)).progress == "First"
        with pytest.raises(InvalidTransition):
            await director.transition(job.id, JobState.FAILED, error="Late failure")
        history = await director.context(job.id)
        assert len([e for e in history["events"] if e["type"] == "state_changed"
                    and e["payload"]["to"] == "completed"]) == 1
    finally:
        await director.stop()


@pytest.mark.asyncio
@pytest.mark.parametrize("check", [
    {"path": "missing.txt"}, {"path": "report.txt", "contains": "absent"},
    {"path": "../outside.txt"}, {"path": "report.txt", "min_chars": 100},
])
async def test_verifier_rejects_missing_wrong_or_outside_artifacts(tmp_path: Path, check):
    workspace = WorkspaceService(tmp_path / "workspace")
    await workspace.write_text("report.txt", "Private contents")
    (tmp_path / "outside.txt").write_text("Outside contents")
    verdict = await verify_workspace_checks(workspace, parse_success_checks([check]))
    assert verdict["status"] == "failed"
    assert "Private contents" not in json.dumps(verdict)
    assert "Outside contents" not in json.dumps(verdict)


def test_success_checks_are_bounded_and_typed():
    with pytest.raises(ValueError):
        parse_success_checks([{"path": "a"}] * 17)
    with pytest.raises(ValueError):
        parse_success_checks([{"kind": "shell", "path": "a"}])


@pytest.mark.asyncio
async def test_history_pages_keep_latest_evidence_and_cover_older_events(tmp_path: Path):
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    director = JobDirector(db, EventHub())
    job = await director.create(JobCreate(goal="Long running task"))
    for index in range(75):
        await director._event(job.id, "test_evidence", {"index": index, "text": "x" * 1200})
    page = await director.context(job.id)
    assert page["events"][-1]["payload"]["index"] == 74
    assert page["history"]["has_more"]
    indices = []
    while True:
        assert len(json.dumps(page["events"], ensure_ascii=False)) <= 24_000
        indices.extend(e["payload"]["index"] for e in page["events"] if e["type"] == "test_evidence")
        if not page["history"]["has_more"]:
            break
        page = await director.context(job.id, before_event_id=page["history"]["next_before_event_id"])
    assert sorted(indices) == list(range(75))


@pytest.mark.asyncio
async def test_retried_completion_does_not_reverify_or_overwrite(tmp_path: Path):
    db = Database(tmp_path / "ren.db")
    await db.initialize()
    director = JobDirector(db, EventHub())
    job = await director.create(JobCreate(goal="Checked task", success_checks=[{"path": "a"}]))
    await director.transition(job.id, JobState.RUNNING)
    calls = []
    async def verifier(checks):
        calls.append(checks)
        return {"status": "passed", "scope": "test", "checks": []}
    first = await director.complete(job.id, "First", {"value": 1}, verifier)
    second = await director.complete(job.id, "Second", {"value": 2}, verifier)
    assert first == second
    assert len(calls) == 1
