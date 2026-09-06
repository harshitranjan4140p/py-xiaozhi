# Ren capability and reliability audit

Date: 2026-09-05. Scope: current working tree, preserving earlier local changes.

## Assessment

Ren has a substantial tool platform: native Windows input and UI Automation,
an isolated browser, voice, durable jobs, versioned memory, research, proactive
signals, coding delegation, and new graph/custom-skill functionality. Its main
gap is reliable coordination and evidence of success, rather than the sheer
number of tools. Adding frameworks or stronger persona instructions alone does
not close that gap.

A Marvel-style assistant is a useful product aspiration, not a capability this
patch can claim to deliver. Ren still depends on its connected XiaoZhi model for
reasoning and visual interpretation. This review made no model change and did
not measure live autonomous task success.

## Fixed in this change

| Gap and evidence | Change | Practical effect |
| --- | --- | --- |
| `tools.py::_jobs_complete` accepted any reported result after a nominal verifying state | Added declared workspace checks, read through `WorkspaceService` before completion | Missing or incorrect artifacts keep the job open for repair |
| `memory.py::record_task_outcome` called reported results verified and stored them at confidence 1.0 | Verification comes from Core's job event, not model result fields; unchecked outcomes are unconfirmed at 0.6 | An unsupported success claim no longer becomes a confirmed procedural memory through this path |
| `jobs.py::transition` allowed same-state terminal writes and concurrent duplicate notification scheduling | Serialized transitions; terminal retries return the existing result; late progress is ignored | Retry messages preserve the original completion result and notify once within the running process |
| `jobs.py::context` returned all historical events on every claim | Recent history is bounded to 64 events and 24,000 serialized characters, with pagination | Long jobs retain recent evidence without continually expanding the history packet |
| Presence notifications requested the latest job, which could have changed | Completion notifications identify their exact job and explain verification status | Delayed notifications target the intended result |

The previous OSWorld review also added minimal recovery receipts for successful
browser actions and workspace writes. Those are now covered by executed tests.
They require re-observation and do not authorize blind replay.

## How the new checks are used

Presence or an API caller can declare checks when delegating a workspace task:

```json
{
  "goal": "Write a report containing the required finding",
  "success_checks": [
    {
      "kind": "workspace_text",
      "path": "reports/result.txt",
      "contains": "Required finding",
      "min_chars": 100
    }
  ]
}
```

Pass these fields to `ren.jobs.delegate` or the existing JobCreate API. The checks
are saved with the job, visible on claim, and cannot be changed by a completion
call. `ren.jobs.complete` reads the file, checks its length and optional substring,
and records only the check outcome, not the file contents. Existing workspace
path confinement and file-size limits still apply. Up to 16 checks are allowed.

Failure leaves the job in its active state and returns an error so Operator can
repair the artifact and retry. Jobs without declared checks remain compatible
but explicitly carry `result.verification.status = "unverified"`. A passing check
means only that the declared conditions matched: it does not establish the
truthfulness or overall quality of a report. Memory preserves that limited scope.
Unconfirmed reported outcomes remain available for review/curation and explicit
unconfirmed retrieval; normal confirmed-only recall excludes them.

History responses include `history.has_more` and `history.next_before_event_id`.
Use the cursor as `before_event_id` in `ren.jobs.context` to retrieve earlier pages.
Oversized individual payloads are marked as excerpts; complete events remain in
SQLite. The history budget does not cap the separate goal/context/memory packet.

## Important remaining gaps, in priority order

1. **Live execution readiness.** Windows Application Control currently blocks the
   project Python executable and some project native extensions in this session.
   This prevents claiming that the normal app launches or that all integrations
   work. No Windows security policy was disabled or changed.
2. **Verification beyond text artifacts.** Browser actions, desktop workflows,
   sent messages, and complex document content still need appropriate independent
   checks. Screen snapshots and tool return codes alone do not prove a goal was
   achieved. Start with disposable local browser/desktop tasks and fixed outcomes.
3. **Model and voice latency.** The model runs through external XiaoZhi sessions;
   local ADK dispatch does not increase its reasoning capacity. Record completion
   rates, tool errors, reconnects, and turn latency on actual user tasks before
   deciding whether to add another model backend.
4. **Notification durability.** Exact job IDs now address the wrong-result race,
   but a durable notification inbox is still needed for crash-time delivery and
   acknowledgment. The current in-process callback does not guarantee delivery
   if Core exits at the wrong time.
5. **Custom skills and graph learning need evaluation.** The current tree adds
   executable skills and a shared graph. Registration and a successful process
   exit do not establish semantic correctness. Per-skill fixtures, output checks,
   cancellation tests, and evidence provenance should precede automatic trust.
6. **Long-running missions need stronger recovery guarantees.** Receipts help
   after reconnects but cannot make external side effects exactly-once. Detect
   ambiguous outcomes before replay and add explicit resumable milestones for
   larger missions.

OSWorld remains a later, separate evaluation environment; see
[OSWORLD_V2_ASSESSMENT.md](OSWORLD_V2_ASSESSMENT.md). Native Windows task evaluations
are the closest test of the product the user actually runs.

## Validation

Executed 81 distinct passing tests across completion verification, action checkpoints,
memory, event routing, workspace, timers, memory curator, job notifications, and
XiaoZhi sessions (55 tests in one run, then 36 with 10 overlapping). These include real
temporary SQLite databases and real confined artifact writes/read-back, concurrent
completion attempts, forged verification claims, failed-check repair, and history
pagination. EventHub's WebSocket import is now typing-only, so these core tests
do not require importing the entire HTTP application.

Used the bundled Python 3.12 runtime with its installed Pydantic and appended the
project source/site-packages for the remaining test dependencies. This is not the
normal application interpreter. The broader tool-router suite could not collect:
Windows Application Control blocked Scrapling's `curl_cffi` native dependency.
No live cloud, microphone, browser, or Windows automation test was performed.
The full application and .NET build are not certified by these unit tests.
Python syntax checks and `git diff --check` also passed.

Changes are source edits. No running Ren process was restarted and no live memory
database was migrated or rewritten. Existing historical overconfident memories
remain for a separate evidence-based review; new outcome learning uses the new
rules. Use the normal application restart after validation on the deployment host.
