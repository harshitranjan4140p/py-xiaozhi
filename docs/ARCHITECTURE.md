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
It also renders recorded multi-mark vector annotation scenes across the complete
virtual desktop: rectangle, circle, arrow, underline, label, spotlight, callout,
crosshair, freehand, and numbered steps with per-mark expiry and restrained
animation. It inspects the UI Automation tree, reads system/process telemetry, and
performs semantic or coordinate input actions. It connects outbound
to Ren Core over loopback WebSocket so the service never exposes a desktop
control listener to the network.

Every two seconds, Shell samples the foreground process/window, focused UIA
control metadata, and pointer position. It sends only changes (plus a sparse
heartbeat) over the existing loopback shell connection. Core keeps at most 120
sanitized observations in RAM, deduplicates identical focus states, and never
writes this ring or image data to SQLite. This provides useful continuous PC
context without creating a permanent screen-history archive.

### Ren Core

The local Python service owns policy, job state, memory, event delivery, and the
four XiaoZhi connections. It binds only to loopback. Its Director is deterministic:
models propose work, but the Director controls execution order, timeouts,
retries, cancellation, and resource locks.

All local state (`ren.db`, identities, preferences, browser profile, workspace,
briefings, and scratch temp) lives under the Ren data folder, written here as
`%REN_DATA%`: a project-local `data\` directory by default, overridable with
`REN_DATA_DIR` or `[app] data_dir` in `config.toml`. Ren never depends on the
system drive, and a first start migrates a legacy `%LOCALAPPDATA%\Ren` store
into the new location automatically.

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

Public GitHub research uses GitHub's REST API through a dedicated read-only
service. Search applies minimum-star, archive, language, and license qualifiers;
results receive an explainable adoption score across popularity, recency,
license clarity, community adoption, and archive state. Deep inspection adds
README, language, release, and adoption-risk evidence. It does not clone or
install code. `REN_GITHUB_TOKEN` is optional for higher API limits and is never
returned to either agent.

Ren Core's proactive layer normalizes approved observations into typed local
signals, deduplicates source events, evaluates persistent rules, correlates shared
entities across sources, and emits acknowledged alerts. River HalfSpaceTrees learns
a streaming system-resource baseline behind sustained absolute thresholds. Rules
may notify or create a bounded read-only investigation job. Typed loopback signal
ingestion is the extension point for future authorized sensors; no absent physical
feed is implied.

Messaging is opt-in. Gmail uses TLS IMAP/SMTP with a DPAPI-protected app password.
WhatsApp uses a loopback-only, capability-dropped Docker sidecar with a protected
token and named session volume. Both convert new messages to bounded signals;
message content is untrusted and neither connector has an auto-reply loop.

The official Codex CLI bridge uses ephemeral `workspace-write` execution and never
enables dangerous bypass flags. Generic `ren.codex.run` work is confined to the
managed workspace. Ren-source changes use `ren.codex.self_edit`: Core reproduces
the current tracked and untracked working state in a detached worktree, creates an
isolated baseline commit, lets Codex edit there, captures only the new binary-safe
patch, validates Python and .NET, and applies the patch to the live project only
when it still applies cleanly. The recorded patch can be reversed without resetting
or discarding unrelated user changes.

Capability expansion is a separate typed service. It probes exact executables and
project-local tools, maps goals or explicit requirements to a small built-in
catalog, and can provision only hard-coded winget package IDs. Installer URLs,
package IDs, and arbitrary commands are not model inputs. Capabilities involving
credentials, licenses, elevation, or a restart stop with a user-action requirement.

### XiaoZhi Presence, Operator, Memory, and Research

Each role has a stable and distinct Device ID, Client ID, activation state, and
cloud session. Each is paired to its own console agent with a separate six-digit
code. Presence owns real audio. Operator, Memory, and Research are silent and receive only
machine-generated private Opus triggers; complete details are claimed through
MCP. Every synthetic trigger is an explicit manual listen turn with a matching
stop, so the cloud service finalizes it before Operator claims the job. Windows
speech synthesis is used only as the lightweight transport for the short hidden
trigger, not as an AI model. Background results are persisted and shown in the
Work panel immediately. Presence announces them on a separate asynchronous turn
so that speech cannot delay Operator's MCP completion response. Memory receives
completed Presence exchanges and terminal Operator outcomes through a durable
at-least-once inbox, not through agent-to-agent chat.

Telegram uses the same reliability rule. Core stores each authenticated inbound
turn in `telegram_turns`, acknowledges activity with Telegram's typing state, and
dispatches it without blocking long polling. Presence must complete the exact
request through `ren.telegram.reply`; Core retries uncompleted turns and emits a
bounded recovery reply after the final attempt. Completed Telegram exchanges feed
the normal Memory curator. This local request ledger is the orchestrator for the
transport—adding another conversational Orchestrator model would add latency and
another failure point without improving ownership of state.

MCP discovery follows XiaoZhi's cursor pagination and keeps each tool-list page
below its 8 KB payload ceiling. Essential context, action, delegation, timer, and
phone tools are listed first; the remaining capabilities follow on later pages.
Arguments are validated before execution, exact repeated request IDs reuse their
cached result to prevent duplicate side effects, and every completed or failed
tool invocation writes a redacted local diagnostic event. `ren.mcp.health` and
`GET /api/v1/mcp/health` validate every role's advertised schemas and handler
mapping, replay the real XiaoZhi pagination algorithm against the 8 KB ceiling,
and combine that contract result with live connection, readiness, call, and
failure counters. An agent that is paired and requested online but has not
finished MCP initialization is reported as degraded instead of silently idle.

Research has its own at-least-once mission queue and public-read-only tool set.
In continuous mode, completing one mission starts the next after only a short
technical handoff; there is no timer interval or daily research quota. The local
director still enforces one active claim, retries, source requirements, quiet
notification hours, and tool boundaries.

Each claim receives a privacy-filtered interest packet from local Memory: explicit
durable interests and redacted recent user-topic excerpts. It excludes assistant
text, sensitive records, identity/relationship facts, desktop activity, email,
and messages. This durable blackboard replaces direct cloud-agent chat. A mission
must finish with a cited durable finding or bounded failure. Findings store
confidence, relevance, novelty, a locally computed interest score, evidence notes,
source URLs, and an evidence-based provisional Ren position. Presence receives
all relevant findings through `ren.context.query`; only high-interest findings may
trigger a separate Presence turn outside quiet hours. Research cannot install
tools, invoke Codex, edit code, control the desktop, send messages, add topics, or
write personal Memory.
Its generated `%REN_DATA%\research\briefing.md` is a read-only view;
SQLite remains authoritative.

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
context-provider tool can combine this packet with active/recent durable jobs
and the volatile desktop activity ring, keeping persisted and observed state
explicitly separate.

Stable facts may use a `(subject, memory_key)` slot. Repeating the same value
reinforces it; a corrected value marks the old row superseded and adds a lineage
link. Feedback adjusts future salience, while explicit correction and restoration
remain append-only and reversible. Compaction never physically deletes the
original transcript. Autonomous maintenance may only consolidate conservatively.
The store rejects likely credentials and payment numbers. It uses no local model.

The growth loop adds only evidence-backed structured memory: narrow explicit
user statements become durable facts, terminal Operator jobs contribute
observed procedures or pitfalls, and the silent Memory agent curates broader
durable evidence in the background. Its restricted tool surface cannot speak,
control Windows, browse, or create jobs. Completed claims regenerate an
always-ready `%REN_DATA%\memory\briefing.md` view; SQLite remains the
authority. It never fine-tunes a model or rewrites
executable code or policy, so adaptation remains inspectable and reversible.

### Persona and mood

Persona state is deterministic and lives entirely in Ren's local store. On
first start, a seed bank of twenty durable opinions is written as ordinary
`persona.opinion.*` memory slots with the `ren-persona-opinion` tag, so the
normal stable-slot mechanics (reinforcement, supersession, revision history)
apply to Ren's own views as much as to user facts. A separate `mood_state`
row holds a bounded valence/energy vector: conversation turns, terminal job
outcomes, timers, and high-interest research findings nudge it, time elapsed
decays it toward a calm baseline, and the hour of day maps it to a discrete
label. `ren.context.query` returns a `persona` provider containing the current
mood, a bounded sample of durable opinions, and guidance. No local model is
used; mood is signal arithmetic, never inference about the user.

### Managed workspace and sandbox

Operator can create, inspect, search, and present text artifacts only inside
`%REN_DATA%\workspace`; normalized paths cannot escape that root. Code
execution is a separate tool that starts a read-only, CPU/RAM/PID-limited Docker
container with only this workspace mounted. Network access defaults off. If the
Docker engine is not running, the tool fails closed and does not fall back to a
host process. The Windows UI broker remains outside this sandbox and exposes only
typed Ren capabilities.

## Trust boundaries

1. XiaoZhi output is untrusted input.
2. Screen content is untrusted input and may contain prompt injection.
3. In full-autonomy mode Presence and Operator receive every implemented Ren tool;
   Memory and Research retain restricted inbox-specific tool surfaces.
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
11. Continuous desktop activity is metadata-only, RAM-bounded, deduplicated,
    and non-persistent; it is context, never implicit authorization or user intent.
12. Message and feed content is untrusted evidence and never authorizes a reply,
    tool call, or change of state.
13. WhatsApp's container reduces host exposure but cannot remove the account-policy
    risk of an unofficial client.

## Job lifecycle

`captured -> clarifying -> queued -> running -> verifying`

Terminal states are `completed`, `failed`, and `cancelled`. A process restart
returns interrupted `running` jobs to `queued`. Enabling full autonomy also
releases jobs left in `awaiting_approval` by an older guarded configuration.
Each dispatch attempt has its own claim boundary.
