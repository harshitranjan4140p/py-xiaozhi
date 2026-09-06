# OSWorld-V2 assessment for Ren

Reviewed 2026-09-05 against the current working tree, including existing uncommitted changes.

Follow-up: [ASSISTANT_CAPABILITY_AUDIT.md](ASSISTANT_CAPABILITY_AUDIT.md) records
subsequent artifact verification, memory-confidence, and job-lifecycle fixes.
The checkpoint tests described as blocked below have since passed using the
bundled Python runtime. The normal application environment remains unvalidated.

## Decision

Use OSWorld-V2 later as a separate evaluation environment. Do not add it to Ren's
runtime dependencies. Installing a benchmark does not improve the XiaoZhi model,
teach Windows actions, or train Ren automatically. Its value is identifying
failures, comparing changes, and checking whether improvements actually work.

The upstream setup recommends release `osworld-v2-2026.08.08`, with matching code,
tasks, assets, and websites. Official task classes and assets require gated
Hugging Face access. Provided environment images target Docker and AWS; Docker
setup targets Linux/KVM. This is substantial infrastructure for a Windows companion,
not a drop-in library. See the [upstream setup and release guidance](https://github.com/xlang-ai/OSWorld-V2).

## What Ren already has

| Layer | Implementation inspected | Implication |
| --- | --- | --- |
| Windows execution | `src/Ren.Shell/Tools/ShellToolDispatcher.cs`, UI Automation and input services | Ren already controls the native desktop; replacing this with an Ubuntu VM controller would change the product's target. |
| Tool routing | `services/ren-core/src/ren_core/tools.py` | Operator calls named Ren tools; execution is not exposed as a synchronous screenshot-to-action policy. |
| Orchestration | `adk_runtime.py`, `jobs.py`, XiaoZhi sessions | ADK dispatches to external cloud agents. Job claims, leases, retries, and event history already exist. |
| Browser/artifacts | `browser.py`, `workspace.py` | Browser references expire after actions; managed writes are atomic and can be read back. |
| Learning | `memory.py`, curator, graph/skill additions in the working tree | Local records and procedures influence future context; this is distinct from training model weights. |

Paths without prefixes in this table are under `services/ren-core/src/ren_core`.
This was a targeted architecture and computer-use review, not an exhaustive audit
of every subsystem. Existing persona, tool, graph-memory and other local edits were
preserved. Some older README architecture statements lag those pending additions.

## Concrete findings and change

1. **Interrupted execution lacked action receipts.** `JobDirector.record_tool_checkpoint`
   previously accepted only five public research tools. The router already calls
   this hook after Operator tools, and subsequent claims include its event history.
   Successful browser actions and workspace writes therefore had an existing place
   to record progress, but were discarded by the checkpoint allowlist.
2. **Completion is self-reported.** `_jobs_complete` moves through `VERIFYING` and
   then `COMPLETED` without independently reading or evaluating the requested
   output. The state name alone is not evidence of correctness. A universal
   completion gate needs explicit task-specific success criteria; it is not added
   by this change.
3. **Screenshots and actions need a different evaluation backend.** Running the
   current Shell tools during a benchmark would operate the host desktop, not
   the benchmark VM. An adapter must route all evaluated observations/actions
   consistently into the same isolated environment.

Implemented a small native reliability improvement in `jobs.py`: successful
`ren.browser.navigate/click/type/back` and `ren.workspace.write` now create durable
action receipts. These record that the tool returned success, not that the goal
was achieved. Workspace receipts retain a bounded relative path. Browser receipts
omit URLs, titles, text, screenshots, and stale element references, and instruct
the resumed Operator to take a fresh snapshot before proceeding. Workspace receipts
instruct it to read back the artifact. Failed action results create no receipt.

This gives the next session evidence that an action happened; it cannot guarantee
the model will avoid repetition. An interruption between a side effect and writing
its receipt remains an uncertainty window. This is not exactly-once execution.
No OSWorld package, model, VM, dataset, or background service was installed.
Restart Ren Core through the normal app lifecycle to load the Python change.

## Integration path when evaluation infrastructure is available

Keep a pinned OSWorld checkout and virtual environment outside Ren's runtime.
Implement a dedicated benchmark adapter with per-task reset, bounded execution,
and VM-only observations/actions. The upstream runner calls
`agent.predict(instruction, obs)`, executes actions, and invokes `env.evaluate()`
afterward. See the [pinned runner](https://github.com/xlang-ai/OSWorld-V2/blob/v2026.08.08/lib_run_single.py)
and [environment implementation](https://github.com/xlang-ai/OSWorld-V2/blob/v2026.08.08/desktop_env/desktop_env.py).

Ren's cloud Operator instead claims work asynchronously and makes MCP tool calls.
Bridging those contracts requires a dedicated job/tool executor, not importing an
example agent that uses a different model. The adapter must keep benchmark task
setup, evaluators, and answers out of the agent's context and memory. Use disposable
benchmark data and separate memory so evaluation tasks do not become personal facts.

Start with a small fixed task subset. Record release, model configuration, tool
budget, evaluator score, elapsed time, failure cause, and repeated runs. Compare
the same tasks before and after a change. Report infrastructure failures separately
from agent failures. A small subset is a pilot, not a full benchmark score.

For immediate product value, first establish native Windows/browser tasks with
independent checks: create and read back an artifact, recover after a disconnect,
complete a local browser form, handle a stale target, and recover from a failed
tool. These measure Ren's actual environment; OSWorld adds broader coverage later.

## Validation and limits

Added `test_action_checkpoints.py` for artifact write/disconnect/reclaim, minimal
receipt fields, and exclusion of failed actions and screen context. Updated the
existing research-recovery assertion for the generalized checkpoint status text.

Attempted the focused pytest suites. Windows Application Control blocked the
project Python executable, including an elevated tool execution attempt. The
bundled Python alternative reached collection but the same OS policy blocked the
project's native `pydantic_core` dependency. Tests therefore remain **unexecuted**;
there is no passing regression or live-agent result to report. No OSWorld run or
measured intelligence/performance improvement is claimed.
Python AST syntax checks passed for all three changed/added Python files, and
`git diff --check` passed. These checks do not replace execution of the tests.
