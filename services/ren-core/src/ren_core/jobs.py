from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Awaitable, Callable
from uuid import uuid4

from .database import Database
if TYPE_CHECKING:
    from .events import EventHub
from .verification import WorkspaceSuccessCheck, parse_success_checks
from .models import (
    ApprovalRequest,
    JobCreate,
    JobRecord,
    JobState,
)

OperatorDispatch = Callable[[JobRecord], Awaitable[bool]]
CompletionNotify = Callable[[JobRecord], Awaitable[None]]


class InvalidTransition(ValueError):
    pass


class JobDirector:
    OPERATOR_LEASE = timedelta(seconds=90)
    CHECKPOINT_TOOLS = {
        "ren.web.search",
        "ren.web.extract",
        "ren.research.collect",
        "ren.github.search",
        "ren.github.inspect",
    }
    ACTION_CHECKPOINT_TOOLS = {
        "ren.browser.navigate",
        "ren.browser.click",
        "ren.browser.type",
        "ren.browser.back",
        "ren.workspace.write",
    }
    TRANSITIONS: dict[JobState, set[JobState]] = {
        JobState.CAPTURED: {JobState.CLARIFYING, JobState.QUEUED, JobState.CANCELLED},
        JobState.CLARIFYING: {JobState.QUEUED, JobState.CANCELLED},
        JobState.QUEUED: {JobState.RUNNING, JobState.CANCELLED, JobState.FAILED},
        JobState.RUNNING: {
            JobState.QUEUED,
            JobState.AWAITING_APPROVAL,
            JobState.VERIFYING,
            JobState.COMPLETED,
            JobState.FAILED,
            JobState.CANCELLED,
        },
        JobState.AWAITING_APPROVAL: {
            JobState.QUEUED,
            JobState.CANCELLED,
            JobState.FAILED,
        },
        JobState.VERIFYING: {
            JobState.COMPLETED,
            JobState.FAILED,
            JobState.CANCELLED,
        },
        JobState.COMPLETED: set(),
        JobState.FAILED: set(),
        JobState.CANCELLED: set(),
    }

    def __init__(self, database: Database, events: EventHub) -> None:
        self.db = database
        self.events = events
        self._dispatch: OperatorDispatch | None = None
        self._completion_notify: CompletionNotify | None = None
        self._worker_task: asyncio.Task[None] | None = None
        self._lease_task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._stopping = False
        self._resource_locks: dict[str, asyncio.Lock] = {}
        self._claim_lock = asyncio.Lock()
        self._transition_lock = asyncio.Lock()
        self._claim_watchdogs: set[asyncio.Task[None]] = set()
        self._notification_tasks: set[asyncio.Task[None]] = set()
        self._retry_tasks: dict[str, asyncio.Task[None]] = {}

    def set_operator_dispatch(self, callback: OperatorDispatch) -> None:
        self._dispatch = callback

    def set_completion_notify(self, callback: CompletionNotify) -> None:
        self._completion_notify = callback

    def wake(self) -> None:
        """Retry queued work after an external capability becomes available."""
        self._wake.set()

    def _schedule_retry(self, job_id: str, attempt: int = 1) -> None:
        """Retry transport failures without turning them into job failures."""

        existing = self._retry_tasks.get(job_id)
        if existing is not None and not existing.done():
            return
        delay = min(60.0, max(5.0, float(attempt) * 10.0))

        async def wake_later() -> None:
            try:
                await asyncio.sleep(delay)
                current = await self.get(job_id)
                if (
                    not self._stopping
                    and current is not None
                    and current.state is JobState.QUEUED
                ):
                    self._wake.set()
            finally:
                if self._retry_tasks.get(job_id) is asyncio.current_task():
                    self._retry_tasks.pop(job_id, None)

        self._retry_tasks[job_id] = asyncio.create_task(
            wake_later(), name=f"operator-retry-{job_id}"
        )

    async def start(self) -> None:
        if self._worker_task is not None and not self._worker_task.done():
            return
        self._stopping = False
        self._worker_task = asyncio.create_task(
            self._supervise("job-director", self._worker), name="ren-job-director"
        )
        self._lease_task = asyncio.create_task(
            self._supervise("operator-lease", self._lease_watchdog),
            name="ren-operator-lease",
        )
        self._wake.set()

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._worker_task:
            await self._worker_task
            self._worker_task = None
        if self._lease_task:
            self._lease_task.cancel()
            await asyncio.gather(self._lease_task, return_exceptions=True)
            self._lease_task = None
        for task in list(self._claim_watchdogs):
            task.cancel()
        if self._claim_watchdogs:
            await asyncio.gather(*self._claim_watchdogs, return_exceptions=True)
        self._claim_watchdogs.clear()
        for task in list(self._notification_tasks):
            task.cancel()
        if self._notification_tasks:
            await asyncio.gather(*self._notification_tasks, return_exceptions=True)
        self._notification_tasks.clear()
        for task in list(self._retry_tasks.values()):
            task.cancel()
        if self._retry_tasks:
            await asyncio.gather(*self._retry_tasks.values(), return_exceptions=True)
        self._retry_tasks.clear()

    async def create(self, create: JobCreate) -> JobRecord:
        context = dict(create.context)
        checks = parse_success_checks(create.success_checks or context.get("success_checks", []))
        if checks:
            context["success_checks"] = [check.model_dump() for check in checks]
        job = JobRecord(
            goal=create.goal,
            constraints=create.constraints,
            source=create.source,
            priority=create.priority,
            state=JobState.CAPTURED,
        )
        now = job.created_at.isoformat()
        await self.db.execute(
            """
            INSERT INTO jobs(
                id, goal, constraints_json, source, priority, state, progress,
                context_json, result_json, error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)
            """,
            (
                job.id,
                job.goal,
                json.dumps(job.constraints, ensure_ascii=False),
                job.source,
                job.priority,
                job.state.value,
                job.progress,
                json.dumps(context, ensure_ascii=False),
                now,
                now,
            ),
        )
        await self._event(job.id, "created", {"goal": job.goal})
        await self.transition(job.id, JobState.QUEUED, "Queued for Operator")
        self._wake.set()
        return await self.get(job.id) or job

    async def get(self, job_id: str) -> JobRecord | None:
        row = await self.db.fetch_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return self._from_row(row) if row else None

    async def context(self, job_id: str, *, before_event_id: int | None = None) -> dict[str, Any] | None:
        row = await self.db.fetch_one("SELECT * FROM jobs WHERE id = ?", (job_id,))
        if row is None:
            return None
        if before_event_id is not None and before_event_id < 1:
            raise ValueError("before_event_id must be positive")
        events = await self.db.fetch_all(
            "SELECT id, event_type, payload_json, created_at FROM job_events "
            "WHERE job_id = ? "
            + ("AND id < ? " if before_event_id is not None else "")
            + "ORDER BY id DESC LIMIT 65",
            (job_id, before_event_id) if before_event_id is not None else (job_id,),
        )
        history = []
        budget = 24_000
        for event in events[:64]:
            payload = json.loads(event["payload_json"])
            if len(event["payload_json"]) > 12_000:
                payload = {"truncated": True, "excerpt": event["payload_json"][:2000]}
            item = {"id": event["id"], "type": event["event_type"],
                    "payload": payload, "created_at": event["created_at"]}
            cost = len(json.dumps(item, ensure_ascii=False)) + 2
            if cost > budget:
                break
            history.append(item)
            budget -= cost
        has_more = len(events) > len(history)
        return {
            "job": self._from_row(row).model_dump(mode="json"),
            "context": json.loads(row["context_json"]),
            "events": list(reversed(history)),
            "history": {"has_more": has_more,
                        "next_before_event_id": history[-1]["id"] if has_more and history else None},
        }

    async def claim_next(self) -> dict[str, Any] | None:
        """Claim the oldest current dispatch attempt without speaking its UUID.

        A job may be dispatched more than once, especially after an approval.
        Claims are therefore scoped to the latest dispatch attempt instead of
        permanently excluding every job that was ever claimed. The whole
        read-modify-write runs under a claim lock so two racing callers cannot
        both observe and claim the same dispatch attempt.
        """
        async with self._claim_lock:
            row = await self.db.fetch_one(
                """
                SELECT jobs.* FROM jobs
                WHERE jobs.state='running'
                  AND EXISTS (
                    SELECT 1 FROM job_events dispatch
                    WHERE dispatch.job_id=jobs.id
                      AND dispatch.event_type='operator_dispatch_started'
                  )
                  AND COALESCE((
                    SELECT MAX(claimed.id) FROM job_events claimed
                    WHERE claimed.job_id=jobs.id
                      AND claimed.event_type='operator_claimed'
                  ), 0) < (
                    SELECT MAX(dispatch.id) FROM job_events dispatch
                    WHERE dispatch.job_id=jobs.id
                      AND dispatch.event_type='operator_dispatch_started'
                  )
                ORDER BY jobs.priority DESC, jobs.created_at ASC
                LIMIT 1
                """
            )
            if row is None:
                return None
            job_id = str(row["id"])
            await self._event(job_id, "operator_claimed", {})
            await self.set_progress(job_id, "Operator claimed job")
            return await self.context(job_id)

    async def list(self, limit: int = 50) -> list[JobRecord]:
        rows = await self.db.fetch_all(
            "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
        )
        return [self._from_row(row) for row in rows]

    async def latest_terminal(self) -> JobRecord | None:
        row = await self.db.fetch_one(
            """
            SELECT * FROM jobs
            WHERE state IN ('completed', 'failed', 'cancelled')
            ORDER BY updated_at DESC LIMIT 1
            """
        )
        return self._from_row(row) if row else None

    async def transition(
        self,
        job_id: str,
        target: JobState,
        progress: str = "",
        *,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> JobRecord:
        async with self._transition_lock:
            return await self._transition_locked(
                job_id, target, progress, result=result, error=error,
            )

    async def complete(
        self, job_id: str, summary: str, result: dict[str, Any],
        verifier: Callable[[list[WorkspaceSuccessCheck]], Awaitable[dict[str, Any]]],
    ) -> JobRecord:
        async with self._transition_lock:
            current = await self.get(job_id)
            if current is None:
                raise KeyError(job_id)
            if current.state is JobState.COMPLETED:
                return current
            if not isinstance(result, dict):
                raise ValueError("Job result must be an object")
            if current.state not in {JobState.RUNNING, JobState.VERIFYING}:
                raise InvalidTransition(f"{current.state.value} -> completed")
            row = await self.db.fetch_one("SELECT context_json FROM jobs WHERE id=?", (job_id,))
            checks = parse_success_checks(json.loads(row["context_json"]).get("success_checks", []))
            verification = (await verifier(checks)) if checks else {
                "status": "unverified", "scope": "operator_report", "checks": [],
            }
            await self._event(job_id, "completion_verification", verification)
            if checks and verification.get("status") != "passed":
                raise ValueError("Completion checks failed; inspect the job history, repair the artifact, and retry")
            return await self._transition_locked(
                job_id, JobState.COMPLETED, summary,
                result={**result, "verification": verification},
            )

    async def _transition_locked(
        self,
        job_id: str,
        target: JobState,
        progress: str = "",
        *,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> JobRecord:
        current = await self.get(job_id)
        if current is None:
            raise KeyError(job_id)
        if target != current.state and target not in self.TRANSITIONS[current.state]:
            raise InvalidTransition(f"{current.state.value} -> {target.value}")
        if current.state in {JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED}:
            return current
        now = datetime.now(UTC).isoformat()
        changed = await self._apply_transition(
            job_id, current.state.value, target, progress, result, error, now
        )
        if changed == 0:
            # Either a concurrent writer already moved the job, or the values
            # were identical (a same-state no-op). Re-check and only retry when
            # the transition is still legal from the freshly observed state.
            latest = await self.get(job_id)
            if latest is None:
                raise KeyError(job_id)
            if latest.state == target:
                return latest
            elif target not in self.TRANSITIONS[latest.state]:
                raise InvalidTransition(
                    f"{latest.state.value} -> {target.value} (concurrent change)"
                )
            else:
                await self._apply_transition(
                    job_id, latest.state.value, target, progress, result, error, now
                )
        await self._event(
            job_id,
            "state_changed",
            {
                "from": current.state.value,
                "to": target.value,
                "progress": progress,
                "error": error,
            },
        )
        updated = await self.get(job_id)
        assert updated is not None
        await self.events.broadcast(
            {"type": "job.updated", "payload": updated.model_dump(mode="json")}
        )
        if target in {JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED}:
            self._wake.set()
        if (
            target != current.state
            and target in {JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED}
            and self._completion_notify is not None
        ):
            # Result delivery can include a synthesized Presence turn. Never
            # hold the Operator's MCP response open while that separate channel
            # speaks, or the cloud model may retry the completed tool call.
            task = asyncio.create_task(
                self._deliver_completion(updated),
                name=f"job-notify-{job_id}",
            )
            self._notification_tasks.add(task)
            task.add_done_callback(self._notification_tasks.discard)
        return updated

    async def _apply_transition(
        self,
        job_id: str,
        from_state: str,
        target: JobState,
        progress: str,
        result: dict[str, Any] | None,
        error: str | None,
        now: str,
    ) -> int:
        return await self.db.execute(
            """
            UPDATE jobs SET state=?, progress=?, result_json=?, error=?, updated_at=?
            WHERE id=? AND state=?
            """,
            (
                target.value,
                progress,
                json.dumps(result, ensure_ascii=False) if result is not None else None,
                error,
                now,
                job_id,
                from_state,
            ),
        )

    async def _deliver_completion(self, job: JobRecord) -> None:
        if self._completion_notify is None:
            return
        try:
            await self._completion_notify(job)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.db.audit(
                "system",
                "job.completion_notification_failed",
                job.id,
                {"error": str(exc)},
            )

    async def set_progress(self, job_id: str, progress: str) -> JobRecord:
        async with self._transition_lock:
            return await self._set_progress_locked(job_id, progress)

    async def _set_progress_locked(self, job_id: str, progress: str) -> JobRecord:
        current = await self.get(job_id)
        if current is None:
            raise KeyError(job_id)
        if current.state in {JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED}:
            return current
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            "UPDATE jobs SET progress=?, updated_at=? WHERE id=?",
            (progress, now, job_id),
        )
        await self._event(job_id, "progress", {"message": progress})
        updated = await self.get(job_id)
        assert updated is not None
        await self.events.broadcast(
            {"type": "job.updated", "payload": updated.model_dump(mode="json")}
        )
        return updated

    async def heartbeat_operator(
        self, tool_name: str, *, record_event: bool = False
    ) -> str | None:
        """Renew the currently claimed Operator job while a tool is active."""

        row = await self.db.fetch_one(
            """
            SELECT jobs.id FROM jobs
            WHERE jobs.state='running'
              AND COALESCE((
                SELECT MAX(claimed.id) FROM job_events claimed
                WHERE claimed.job_id=jobs.id
                  AND claimed.event_type='operator_claimed'
              ), 0) > COALESCE((
                SELECT MAX(dispatch.id) FROM job_events dispatch
                WHERE dispatch.job_id=jobs.id
                  AND dispatch.event_type='operator_dispatch_started'
              ), 0)
            ORDER BY jobs.priority DESC, jobs.created_at ASC
            LIMIT 1
            """
        )
        if row is None:
            return None
        job_id = str(row["id"])
        await self.db.execute(
            "UPDATE jobs SET updated_at=? WHERE id=? AND state='running'",
            (datetime.now(UTC).isoformat(), job_id),
        )
        if record_event:
            await self._event(
                job_id, "operator_tool_activity", {"tool_name": tool_name}
            )
        return job_id

    async def record_tool_checkpoint(
        self, job_id: str, tool_name: str, result: dict[str, Any]
    ) -> None:
        """Persist research evidence and minimal action receipts across reconnects.

        Background voice sessions are short-lived. Without a durable checkpoint,
        a productive Operator loses every search result when the cloud closes the
        turn and starts again from zero on reconnect.
        """

        if tool_name in self.ACTION_CHECKPOINT_TOOLS:
            if result.get("ok") is not True or result.get("error"):
                return
            # Browser URLs, titles, refs and typed text may be private or stale.
            # A receipt records execution, never independent task verification.
            receipt: dict[str, Any] = {
                "ok": True,
                "verification_required": True,
                "next_step": (
                    "Take a fresh browser snapshot and verify current state before "
                    "continuing. Do not blindly replay this action."
                ),
            }
            if tool_name == "ren.workspace.write":
                path = result.get("path")
                if isinstance(path, str):
                    receipt["path"] = path[:2048]
                receipt["next_step"] = (
                    "Read the workspace artifact to verify its current contents "
                    "before continuing. Do not blindly repeat the write."
                )
            result = receipt
        elif tool_name not in self.CHECKPOINT_TOOLS:
            return
        encoded = json.dumps(result, ensure_ascii=False, default=str)
        await self._event(
            job_id,
            "operator_tool_checkpoint",
            {
                "tool_name": tool_name,
                "result_json": encoded[:8000],
                "truncated": len(encoded) > 8000,
            },
        )

    async def operator_disconnected(self) -> None:
        """Return an interrupted claimed turn to the durable queue immediately."""

        await self._recover_interrupted_running(
            "Operator connection ended before the job produced a terminal result"
        )

    async def cancel(self, job_id: str, actor: str = "user") -> JobRecord:
        job = await self.get(job_id)
        if job is None:
            raise KeyError(job_id)
        if job.state in {JobState.COMPLETED, JobState.FAILED, JobState.CANCELLED}:
            return job
        cancelled = await self.transition(job_id, JobState.CANCELLED, f"Cancelled by {actor}")
        await self.db.audit(actor, "job.cancelled", job_id, {})
        return cancelled

    async def request_approval(self, request: ApprovalRequest) -> dict[str, Any]:
        approval_id = str(uuid4())
        now = datetime.now(UTC)
        expires_at = now + timedelta(seconds=request.expires_in_seconds)
        await self.db.execute(
            """
            INSERT INTO approvals(
                id, job_id, tool_name, arguments_json, permission_class, reason,
                target_process, target_window, state, created_at, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
            """,
            (
                approval_id,
                request.job_id,
                request.tool_name,
                json.dumps(request.arguments, ensure_ascii=False),
                request.permission_class.value,
                request.reason,
                request.target_process,
                request.target_window,
                now.isoformat(),
                expires_at.isoformat(),
            ),
        )
        job = await self.get(request.job_id)
        if job and job.state is JobState.RUNNING:
            await self.transition(
                request.job_id,
                JobState.AWAITING_APPROVAL,
                f"Approval required: {request.reason}",
            )
        payload = {
            "id": approval_id,
            **request.model_dump(mode="json"),
            "state": "pending",
            "created_at": now.isoformat(),
            "expires_at": expires_at.isoformat(),
        }
        await self.events.broadcast({"type": "approval.requested", "payload": payload})
        return payload

    async def decide_approval(
        self, approval_id: str, approved: bool, actor: str
    ) -> dict[str, Any] | None:
        row = await self.db.fetch_one(
            "SELECT * FROM approvals WHERE id = ?", (approval_id,)
        )
        if row is None or row["state"] != "pending":
            return None
        now = datetime.now(UTC)
        expired = datetime.fromisoformat(row["expires_at"]) <= now
        state = "expired" if expired else ("approved" if approved else "denied")
        await self.db.execute(
            "UPDATE approvals SET state=?, decided_at=?, decided_by=? WHERE id=?",
            (state, now.isoformat(), actor, approval_id),
        )
        if state == "approved":
            job = await self.get(row["job_id"])
            if job and job.state is JobState.AWAITING_APPROVAL:
                await self.transition(row["job_id"], JobState.QUEUED, "Approval granted")
                self._wake.set()
        elif state == "denied":
            job = await self.get(row["job_id"])
            if job and job.state is JobState.AWAITING_APPROVAL:
                await self.transition(row["job_id"], JobState.CANCELLED, "Approval denied")
        elif state == "expired":
            # An expired approval must never strand the held job. Return it to
            # the queue so the retried tool call can request a fresh approval.
            job = await self.get(row["job_id"])
            if job and job.state is JobState.AWAITING_APPROVAL:
                await self.transition(
                    row["job_id"],
                    JobState.QUEUED,
                    "Approval expired; job returned to queue",
                )
                self._wake.set()
        await self.db.audit(actor, f"approval.{state}", approval_id, {"job_id": row["job_id"]})
        payload = {"id": approval_id, "job_id": row["job_id"], "state": state}
        await self.events.broadcast({"type": "approval.decided", "payload": payload})
        return payload

    async def approval_for(
        self, job_id: str, tool_name: str, arguments: dict[str, Any]
    ) -> bool:
        now = datetime.now(UTC).isoformat()
        row = await self.db.fetch_one(
            """
            SELECT * FROM approvals
            WHERE job_id=? AND tool_name=? AND arguments_json=? AND state='approved'
              AND expires_at > ?
            ORDER BY created_at DESC LIMIT 1
            """,
            (job_id, tool_name, json.dumps(arguments, ensure_ascii=False), now),
        )
        return row is not None

    async def pending_approvals(self) -> list[dict[str, Any]]:
        now = datetime.now(UTC).isoformat()
        rows = await self.db.fetch_all(
            "SELECT * FROM approvals WHERE state='pending' AND expires_at > ? "
            "ORDER BY created_at ASC",
            (now,),
        )
        return [
            {
                "id": row["id"],
                "job_id": row["job_id"],
                "tool_name": row["tool_name"],
                "arguments": json.loads(row["arguments_json"]),
                "permission_class": row["permission_class"],
                "reason": row["reason"],
                "target_process": row["target_process"],
                "target_window": row["target_window"],
                "state": row["state"],
                "created_at": row["created_at"],
                "expires_at": row["expires_at"],
            }
            for row in rows
        ]

    async def release_approval_holds(self, actor: str = "system:full-autonomy") -> int:
        """Authorize old approval records and resume every held job.

        Full-autonomy mode has no interactive approval stage. This also repairs
        jobs created under an earlier policy, including holds whose approval
        window expired while Ren was stopped.
        """
        now = datetime.now(UTC).isoformat()
        approvals = await self.db.fetch_all(
            "SELECT id, job_id FROM approvals WHERE state='pending' ORDER BY created_at ASC"
        )
        for approval in approvals:
            await self.db.execute(
                "UPDATE approvals SET state='approved', decided_at=?, decided_by=? WHERE id=?",
                (now, actor, approval["id"]),
            )
            await self.db.audit(
                actor,
                "approval.auto_approved",
                approval["id"],
                {"job_id": approval["job_id"]},
            )
            await self.events.broadcast(
                {
                    "type": "approval.decided",
                    "payload": {
                        "id": approval["id"],
                        "job_id": approval["job_id"],
                        "state": "approved",
                    },
                }
            )

        held_jobs = await self.db.fetch_all(
            "SELECT id FROM jobs WHERE state='awaiting_approval' ORDER BY created_at ASC"
        )
        for job in held_jobs:
            await self.transition(
                str(job["id"]),
                JobState.QUEUED,
                "Full autonomy enabled; approval hold released",
            )
        if held_jobs:
            self._wake.set()
        return len(held_jobs)

    async def _worker(self) -> None:
        while not self._stopping:
            await self._wake.wait()
            self._wake.clear()
            if self._stopping:
                break
            while not self._stopping:
                active = await self.db.fetch_one(
                    "SELECT id FROM jobs WHERE state IN ('running', 'verifying') LIMIT 1"
                )
                if active is not None:
                    break
                row = await self.db.fetch_one(
                    "SELECT * FROM jobs WHERE state='queued' "
                    "ORDER BY priority DESC, created_at ASC LIMIT 1"
                )
                if row is None:
                    break
                job = self._from_row(row)
                if self._dispatch is None:
                    await self.set_progress(job.id, "Waiting for Operator connection")
                    break
                lock_key = self._resource_key(json.loads(row["context_json"]))
                if len(self._resource_locks) > 256:
                    stale_keys = [
                        key
                        for key, candidate in self._resource_locks.items()
                        if not candidate.locked()
                    ]
                    for key in stale_keys:
                        self._resource_locks.pop(key, None)
                lock = self._resource_locks.setdefault(lock_key, asyncio.Lock())
                if lock.locked():
                    break
                async with lock:
                    await self.transition(job.id, JobState.RUNNING, "Dispatched to Operator")
                    # Record the attempt before sending the trigger. The model
                    # can call claim as soon as manual audio is finalized, so
                    # recording this afterward creates a real race.
                    await self._event(job.id, "operator_dispatch_started", {})
                    try:
                        accepted = await self._dispatch(job)
                    except Exception as exc:
                        # A socket can disappear between readiness and handoff.
                        # Preserve the job: transport failure is not task failure.
                        prior_failures = await self.db.fetch_one(
                            "SELECT COUNT(*) AS count FROM job_events "
                            "WHERE job_id=? AND event_type='operator_dispatch_failed'",
                            (job.id,),
                        )
                        attempt = (int((prior_failures or {}).get("count", 0)) + 1)
                        await self.transition(
                            job.id,
                            JobState.QUEUED,
                            f"Operator handoff interrupted ({exc}); retrying when ready",
                        )
                        await self._event(
                            job.id,
                            "operator_dispatch_failed",
                            {"error": str(exc), "attempt": attempt, "retrying": True},
                        )
                        self._schedule_retry(job.id, attempt)
                        break
                    if not accepted:
                        latest = await self.get(job.id)
                        if latest and latest.state is JobState.RUNNING:
                            await self.transition(
                                job.id,
                                JobState.QUEUED,
                                "Operator unavailable; will retry",
                            )
                            await self._event(
                                job.id,
                                "operator_dispatch_deferred",
                                {"reason": "operator_not_tools_ready"},
                            )
                            self._schedule_retry(job.id)
                        break
                    latest = await self.get(job.id)
                    if latest is None or latest.state is not JobState.RUNNING:
                        # A connection-loss callback may already have returned
                        # this attempt to the queue while the audio trigger was
                        # finishing. Do not create a phantom notified attempt.
                        break
                    # One XiaoZhi Operator is intentionally serial. A terminal
                    # transition wakes the director for the next queued job.
                    await self._event(job.id, "operator_notified", {})
                    watchdog = asyncio.create_task(
                        self._ensure_operator_claim(job.id),
                        name=f"operator-claim-{job.id}",
                    )
                    self._claim_watchdogs.add(watchdog)
                    watchdog.add_done_callback(self._claim_watchdogs.discard)
                    break

    async def _supervise(
        self, name: str, worker: Callable[[], Awaitable[None]]
    ) -> None:
        backoff = 1.0
        while not self._stopping:
            try:
                await worker()
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                try:
                    await self.db.audit(
                        "runtime", "background.worker_restarted", name,
                        {"error": type(exc).__name__},
                    )
                except Exception:
                    pass
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 30.0)

    async def _lease_watchdog(self) -> None:
        while not self._stopping:
            await asyncio.sleep(15)
            await self._expire_stale_approvals()
            cutoff = (datetime.now(UTC) - self.OPERATOR_LEASE).isoformat()
            stale = await self.db.fetch_one(
                "SELECT id FROM jobs WHERE state='running' AND updated_at < ? "
                "ORDER BY priority DESC, created_at ASC LIMIT 1",
                (cutoff,),
            )
            if stale is not None:
                await self._recover_interrupted_running(
                    "Operator job lease expired without progress",
                    expected_job_id=str(stale["id"]),
                )

    async def _expire_stale_approvals(self) -> None:
        """Expire pending approvals whose window elapsed while Ren ran or was
        stopped, and return their held jobs to the queue instead of leaving
        them stranded in `awaiting_approval` forever."""
        now = datetime.now(UTC)
        await self.db.execute(
            """
            UPDATE approvals
            SET state='expired', decided_at=?, decided_by='system:expiry'
            WHERE state='pending' AND expires_at <= ?
            """,
            (now.isoformat(), now.isoformat()),
        )
        held = await self.db.fetch_all(
            """
            SELECT id FROM jobs
            WHERE state='awaiting_approval'
              AND NOT EXISTS (
                SELECT 1 FROM approvals
                WHERE approvals.job_id = jobs.id AND approvals.state = 'pending'
              )
            ORDER BY created_at ASC
            """
        )
        for row in held:
            await self.transition(
                str(row["id"]),
                JobState.QUEUED,
                "Approval expired; job returned to queue",
            )
        if held:
            self._wake.set()

    async def _recover_interrupted_running(
        self, reason: str, *, expected_job_id: str | None = None
    ) -> None:
        row = await self.db.fetch_one(
            "SELECT id FROM jobs WHERE state='running' "
            "ORDER BY priority DESC, created_at ASC LIMIT 1"
        )
        if row is None:
            return
        job_id = str(row["id"])
        if expected_job_id is not None and job_id != expected_job_id:
            return
        attempts_row = await self.db.fetch_one(
            "SELECT COUNT(*) AS count FROM job_events "
            "WHERE job_id=? AND event_type='operator_notified'",
            (job_id,),
        )
        attempts = int((attempts_row or {}).get("count", 0))
        latest_notification = await self.db.fetch_one(
            "SELECT MAX(id) AS id FROM job_events "
            "WHERE job_id=? AND event_type='operator_notified'",
            (job_id,),
        )
        checkpoint = await self.db.fetch_one(
            "SELECT 1 FROM job_events WHERE job_id=? "
            "AND event_type='operator_tool_checkpoint' AND id>? LIMIT 1",
            (job_id, int((latest_notification or {}).get("id") or 0)),
        )
        productive = checkpoint is not None
        await self._event(
            job_id,
            "operator_turn_interrupted",
            {
                "reason": reason,
                "attempt": attempts,
                "productive": productive,
                "retrying": True,
            },
        )
        await self.transition(
            job_id,
            JobState.QUEUED,
            (
                "Operator turn ended; resuming with saved tool checkpoints"
                if productive
                else "Operator turn was interrupted; resuming from the durable job ledger"
            ),
        )
        self._schedule_retry(job_id, attempts)

    async def _ensure_operator_claim(self, job_id: str) -> None:
        await asyncio.sleep(30)
        current = await self.get(job_id)
        if current is None or current.state is not JobState.RUNNING:
            return
        claimed = await self.db.fetch_one(
            """
            SELECT 1 FROM job_events claimed
            WHERE claimed.job_id=? AND claimed.event_type='operator_claimed'
              AND claimed.id > COALESCE((
                SELECT MAX(dispatch.id) FROM job_events dispatch
                WHERE dispatch.job_id=claimed.job_id
                  AND dispatch.event_type='operator_dispatch_started'
              ), 0)
            LIMIT 1
            """,
            (job_id,),
        )
        if claimed is not None:
            return
        attempts = await self.db.fetch_one(
            "SELECT COUNT(*) AS count FROM job_events WHERE job_id=? AND event_type='operator_notified'",
            (job_id,),
        )
        await self.transition(
            job_id,
            JobState.QUEUED,
            "Operator did not claim the prompt; preserving job and retrying",
        )
        self._schedule_retry(job_id, int((attempts or {}).get("count", 1)))

    async def _event(
        self, job_id: str, event_type: str, payload: dict[str, Any]
    ) -> None:
        now = datetime.now(UTC).isoformat()
        await self.db.execute(
            "INSERT INTO job_events(job_id, event_type, payload_json, created_at) "
            "VALUES (?, ?, ?, ?)",
            (job_id, event_type, json.dumps(payload, ensure_ascii=False), now),
        )

    @staticmethod
    def _resource_key(context: dict[str, Any]) -> str:
        return str(context.get("target_process") or context.get("target_window") or "desktop")

    @staticmethod
    def _from_row(row: dict[str, Any]) -> JobRecord:
        return JobRecord(
            id=row["id"],
            goal=row["goal"],
            constraints=json.loads(row["constraints_json"]),
            source=row["source"],
            priority=int(row["priority"]),
            state=JobState(row["state"]),
            progress=row["progress"],
            result=json.loads(row["result_json"]) if row["result_json"] else None,
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
