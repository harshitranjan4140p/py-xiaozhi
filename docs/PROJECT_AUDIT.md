# Ren project audit

Audit date: 2026-09-02  
Baseline commit: `4a59ca195620ab0a6bdc4837d199bc0a580eb09d`

## Executive summary

Ren is a local-first Windows assistant composed of a WPF desktop shell and a
Python orchestration service. The design intentionally gives the Shell direct
desktop authority while keeping the Core API and Shell tool bridge on loopback.
The repository also contains a token-protected WhatsApp sidecar and an
experimental Godot avatar client.

The existing test baseline was healthy, but the audit found several boundary,
lifecycle, and event-loop defects that were not covered. The high-confidence
issues were fixed without replacing the user's in-progress persona, memory,
ambient-awareness, or avatar changes.

## System map

| Area | Responsibility | Main boundary |
| --- | --- | --- |
| `src/Ren.Shell` | WPF avatar, audio, UI Automation, overlays, notifications, and direct desktop tools | Trusted local Windows process |
| `services/ren-core` | FastAPI control plane, four XiaoZhi roles, jobs, memory, research, integrations, timers, and policy | Loopback HTTP/WebSocket only |
| `services/ren-whatsapp` | Baileys WhatsApp session and bounded event relay | Token-protected sidecar mapped to host loopback |
| `src/Ren.Avatar3D` | Experimental Godot avatar driven by bounded local UDP input | Loopback UDP |
| `data` | SQLite memory/jobs state, encrypted preferences and connector secrets, generated briefings | Local filesystem; protected from agent file tools |

The important runtime flow is:

1. Ren Shell starts or connects to Ren Core.
2. Core owns durable state, agent sessions, policy, and background directors.
3. Core sends privileged desktop tool requests to the declared Shell executor.
4. Shell serializes those operations and returns results by request ID.
5. Core records durable outcomes in SQLite and sends state/events back to Shell.

## Remediated findings

### Critical

- **Remote control-plane exposure through configuration.** `api_host` previously
  accepted `0.0.0.0` or a LAN address even though privileged endpoints do not
  use network authentication. Configuration now accepts only `127.0.0.1`,
  `::1`, or `localhost`, validates the port range, and the WPF Shell independently
  rejects a non-loopback `REN_CORE_URL`.
- **Approved-root deletion.** The user file tool allowed deletion of an approved
  root itself; the default roots can include the user's home and the repository.
  Root deletion is now rejected and regression-tested.

### High

- **Shell result ownership and disconnect handling.** Any connected shell could
  previously satisfy another executor's request if it knew the request ID, and
  executor loss left requests hanging until timeout. Pending requests are now
  bound to the selected executor and fail immediately on detach.
- **Broken Core reactivation.** Graceful Shell shutdown closed the GitHub HTTP
  client even when the independently hosted Core was expected to reactivate.
  Suspend and final-close lifecycles are now distinct; final shutdown also closes
  the integration HTTP client.
- **Poisoned XiaoZhi session after handshake failure.** A failed hello exchange
  left `connection` populated, so retries incorrectly treated the session as
  connected. Failed handshakes now close and reset all connection state.
- **Unobserved XiaoZhi background tasks.** Pairing and reconnect tasks were
  cancelled without being awaited or cleared. Shutdown now drains and clears
  them and disconnects all sessions independently.
- **Autonomous edits mixed with user work.** The company quality loop calculated
  whether a project was dirty but ignored the result. It now fails closed before
  invoking an agent, records the failed preflight, and preserves the user's
  files. Failed autonomous work is retained on its own branch for inspection
  instead of being destructively deleted while claiming a rollback.
- **Unbounded public page extraction.** Research fetches could buffer and parse
  arbitrarily large responses. HTTP streaming and a 4 MB compressed/decompressed
  processing ceiling now bound memory use.

### Stability and performance

- User-file scans, reads, durable atomic writes, and recursive deletion now run
  off the asyncio event loop. Protected directories are pruned during traversal,
  symlinks are omitted, and concurrent writes use unique temporary files.
- Long Git and project verification subprocesses in the autonomous company now
  run off the Core event loop.
- SQLite WAL mode is set once during initialization instead of on every
  short-lived read connection; connections retain foreign-key enforcement and
  now use an explicit busy timeout.
- Shell broadcasts send concurrently per client, while each client's own send
  lock still preserves message serialization.
- In-flight WPF tool tasks are tracked and drained before synchronization objects
  are disposed, eliminating a shutdown race.
- Static avatar deformation fields are precomputed once. With the current mesh,
  this removes roughly 113,000 Gaussian/exponential evaluations from each
  rendered update (about 13.6 million per second at the 120 Hz cap).

## Validation evidence

- Python: `154 passed`.
- .NET Release build: `0 warnings`, `0 errors`.
- .NET tests: `13 passed`, `0 failed`.
- Avatar validation: one intact portrait, one deformable alpha mouth, and
  `1,576,968` decoded pixels within the configured budget.
- Focused regression groups for the changed paths also pass.
- `git diff --check` reports no whitespace errors.

## Residual risks and recommended follow-up

- Node.js, Docker, and Godot are not installed on the audit host. The WhatsApp
  sidecar, Compose configuration, and Godot client were inspected statically but
  could not be executed here.
- Live Gmail, WhatsApp, XiaoZhi, GitHub, browser, microphone, and speaker flows
  require real credentials/devices and were not exercised. Add opt-in integration
  smoke tests on a dedicated local test account before release.
- Loopback is the primary trust boundary; another process running as the same
  user could still impersonate Core. A per-launch shared secret or named-pipe
  transport would harden the design if the local-host threat model expands.
- Public URL checks block credentials and non-global DNS results before every
  redirect, but address pinning across DNS validation and socket connection is
  not implemented. Consider a transport that verifies the connected peer IP if
  hostile DNS rebinding is in scope.
- The Python `tools.py`, `memory.py`, and `app.py` modules are large and carry
  substantial cross-domain responsibility. Split them by tool domain and route
  group incrementally, with characterization tests, rather than performing a
  broad rewrite.
- Current dependencies emit deprecation warnings for Starlette TestClient and
  Google ADK workflow classes. Schedule narrow migrations before upstream
  removals; these warnings do not currently fail runtime or tests.
