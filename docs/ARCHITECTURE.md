# Architecture

## Components

### Ren Shell

The native Windows process owns all pixels and direct OS interaction. It renders
the approved transparent half-body portrait at the primary screen's bottom-right.
The face, eyes, hair, clothes, and body remain one seamless texture on a connected
WPF triangle mesh. A `CompositionTarget.Rendering` loop supplies display-synchronized
motion. Compact UV deformation fields turn both irises toward the pointer with a
small dead zone, damping, convergence, and intentional target holds. Connected
geometry compresses the eye regions for procedural single/double blinks and moves
the brow regions for cloud-emotion states. Independent damped springs give the
outer hair, ponytail, earrings, and sleeve ornaments different inertia while
retaining the left-to-right ambient breeze. One painted mouth is clipped into
upper/lower lips and continuously coarticulated from PCM openness, width, and
pucker descriptors around a shaded cavity with restrained teeth/tongue shading.
Every field has a smooth falloff, so
there is no independent portrait edge that can open into a transparent crack.
It also renders recorded rectangle, circle, arrow, underline, label, and spotlight
annotations across the complete virtual desktop, inspects the UI Automation tree, reads system/process telemetry, and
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

Recall is hybrid lexical ranking rather than a raw transcript dump: exact title,
tag, content coverage, importance, confidence, tier, and recency all contribute.
Every context packet has a hard character budget and is balanced across five
semantic views: profile, knowledge, episode, procedure, and commitment. A local
context-provider tool can combine this packet with active/recent durable jobs.

Stable facts may use a `(subject, memory_key)` slot. Repeating the same value
reinforces it; a corrected value marks the old row superseded and adds a lineage
link. Feedback adjusts future salience, while explicit correction and restoration
remain append-only and reversible. Compaction never physically deletes the
original transcript. Autonomous maintenance may only consolidate conservatively.
The store rejects likely credentials and payment numbers. It uses no local model.

The growth loop adds only evidence-backed structured memory: narrow explicit
user statements become durable facts, and terminal Operator jobs contribute
observed procedures or pitfalls. It never fine-tunes a model or rewrites
executable code or policy, so adaptation remains inspectable and reversible.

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
   control-center window remains capture-excluded; the avatar and ephemeral
   annotation overlay are intentionally included in ordinary recordings.
10. A workspace folder is path confinement; only Docker is described as a code
    execution sandbox, and unavailable containment always fails closed.

## Job lifecycle

`captured -> clarifying -> queued -> running -> verifying`

Terminal states are `completed`, `failed`, and `cancelled`. A process restart
returns interrupted `running` jobs to `queued`. Enabling full autonomy also
releases jobs left in `awaiting_approval` by an older guarded configuration.
Each dispatch attempt has its own claim boundary.
