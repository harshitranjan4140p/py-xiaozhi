# Architecture

## Components

### Ren Shell

The native Windows process owns all pixels and direct OS interaction. It renders
the transparent six-state rest companion as clipped eye and hair layers, reveals
a full-body action form during jobs/movement/pointing, applies
cursor tracking and damped secondary motion locally, renders annotation
overlays, inspects the UI Automation tree, reads system/process telemetry, and
performs semantic or coordinate input actions. It connects outbound
to Ren Core over loopback WebSocket so the service never exposes a desktop
control listener to the network.

### Ren Core

The local Python service owns policy, job state, memory, event delivery, and the
two XiaoZhi connections. It binds only to loopback. Its Director is deterministic:
models propose work, but the Director controls execution order, timeouts,
retries, cancellation, and resource locks.

Ren Core also owns the Operator's isolated visible Playwright browser, a
public-only web research service, a path-confined artifact workspace, and an
optional resource-limited Docker execution boundary. The browser resolver accepts
URLs, site names, and natural search instructions. It uses Amazon.in and Bing
India by default, retries dynamic redirects, and never attaches to a personal
browser profile. Full-autonomy mode executes observed browser
actions immediately without an interactive approval round trip. Personal
browser processes are still protected from raw input unless the job was created
from an explicit user tab-control request. Public search uses DuckDuckGo with
Bing fallback; extraction uses standard HTTP with Scrapling fallback and rejects
local, private, link-local, and credential-bearing URLs.

### XiaoZhi Presence and Operator

Each role has a stable and distinct Device ID, Client ID, activation state, and
cloud session. Each is paired to its own console agent with a separate six-digit
code. Presence owns real audio. Operator is silent and receives only machine
generated private Opus job triggers; complete job details are claimed through
MCP. Every synthetic trigger is an explicit manual listen turn with a matching
stop, so the cloud service finalizes it before Operator claims the job. Windows
speech synthesis is used only as the lightweight transport for the short hidden
trigger, not as an AI model. Background results are persisted and shown in the
Work panel immediately. Presence announces them on a separate asynchronous turn
so that speech cannot delay Operator's MCP completion response.

### Memory

Operational job state and personal memory are separate. Job state is durable and
checkpointed. Personal memory uses structured SQLite records plus FTS5 search:

- short-term session exchanges expire softly after seven days;
- medium-term episodes include a deterministic transcript archive on shutdown;
- long-term profile facts are durable, and confirmed records are protected.

Recall balances all three tiers. Compaction creates derived records and never
physically deletes the original transcript. Every edit creates an append-only
revision snapshot, and autonomous maintenance may only consolidate conservatively.
The store rejects likely credentials and payment numbers. It uses no local model.

### Managed workspace and sandbox

Operator can create, inspect, search, and present text artifacts only inside
`%LOCALAPPDATA%\Ren\workspace`; normalized paths cannot escape that root. Code
execution is a separate tool that starts a read-only, CPU/RAM/PID-limited Docker
container with only this workspace mounted. Network access defaults off. If the
Docker engine is not running, the tool fails closed and does not fall back to a
host process. The Windows UI broker remains outside this sandbox and exposes only
typed Ren capabilities.

## Trust boundaries

1. XiaoZhi output is untrusted input.
2. Screen content is untrusted input and may contain prompt injection.
3. In full-autonomy mode both cloud roles receive every implemented Ren tool.
4. Ren does not create interactive approval requests in this mode; tool calls
   execute immediately under the signed-in Windows user's permissions.
5. The shell revalidates the foreground window and target element immediately
   before a state-changing action.
6. Overlay drawing never alters the underlying application.
7. Browser references are re-observed after page changes; typing and clicking
   require a fresh page reference but no Ren approval prompt.
8. A shell WebSocket must explicitly advertise the tool-executor capability;
   passive diagnostics clients cannot receive or steal screen/input requests.
9. The avatar is recordable by normal capture software; the control center and
   ephemeral annotation overlay remain capture-excluded.
10. A workspace folder is path confinement; only Docker is described as a code
    execution sandbox, and unavailable containment always fails closed.

## Job lifecycle

`captured -> clarifying -> queued -> running -> verifying`

Terminal states are `completed`, `failed`, and `cancelled`. A process restart
returns interrupted `running` jobs to `queued`. Enabling full autonomy also
releases jobs left in `awaiting_approval` by an older guarded configuration.
Each dispatch attempt has its own claim boundary.
