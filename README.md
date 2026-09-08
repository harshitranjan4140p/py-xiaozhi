# Ren

Ren is a Windows-first embodied AI companion inspired by the experience of a
constant, capable workshop companion. It uses four separately paired XiaoZhi
cloud agents:

- **Presence** owns voice, personality, conversation, and visible guidance.
- **Operator** runs silent autonomous background jobs and tool calls.
- **Memory** silently curates completed exchanges and verified job outcomes into
  Ren's versioned local memory. It has no desktop-control or speaking tools.
- **Research** silently runs an uninterrupted one-mission-at-a-time research
  chain guided by a privacy-filtered Memory interest packet. It stores cited,
  scored findings and evolving provisional positions for Presence.

Google ADK coordinates work without becoming another conversational model.
Presence uses continuous conversational listening by default, without requiring
a wake word. An optional local sherpa-onnx keyword gate remains available through
`REN_WAKE_WORD_ENABLED=true`, but is disabled in the normal configuration. Ren
runs no local LLM, VLM, full-speech ASR, or neural TTS model. Windows' built-in speech engine is used only
to carry short private prompts to the silent Operator, Memory, and Research agents;
that audio is not played to the user.

## Current architecture

- `src/Ren.Shell` — Windows controller, overlay, UI Automation, voice bridge,
  and autonomous Windows actions.
- `services/ren-core` — local API, four-role XiaoZhi bridge, ADK workflow director,
  durable jobs, three-tier session memory plus a durable curator inbox, permissions, free web research, an
  India-aware isolated visible browser, managed artifacts, a fail-closed Docker
  sandbox, proactive signal fusion, Gmail IMAP, Codex CLI delegation, and shell event routing.
- `services/ren-whatsapp` — loopback-only Docker sidecar for opt-in WhatsApp QR
  linking, receive events, and explicit one-to-one sends.
- `config` — autonomy configuration and agent persona contracts.
- `docs` — architecture, security, pairing, and operating documentation.
- `external/py-xiaozhi` — upstream compatibility reference; not modified by Ren.

## Active autonomy mode

- Screenshots are ephemeral unless the user explicitly saves one.
- Foreground-window, focused-control, and pointer context is sampled locally
  into a bounded RAM-only activity ring. It is never written to memory or disk.
- `full_control = true` gives Presence and Operator every implemented Ren tool.
  Memory and Research remain restricted to their durable inbox contracts.
- Browser control, app opening, clicking, and typing execute immediately with
  no interactive Ren approval prompt.
- Existing personal browser tabs remain isolated unless the user explicitly
  asks Ren to operate the current tab; normal web work uses Ren's own profile.
- Ren records tool activity in its local audit database and remains bound by
  the permissions of the signed-in Windows account.
- MCP can be checked from any agent with `ren.mcp.health` or locally through
  `GET /api/v1/mcp/health`; it verifies every role's tool catalog, schemas,
  handlers, XiaoZhi payload pages, live readiness, and recent failures.
- User-file tools (`ren.files.list/read/write/delete`) work only inside
  approved absolute roots (default: the Windows user profile and the Ren
  project folder; extendable under `[files] roots`). Ren's own identities,
  secrets, and memory database are always protected, and deletions are audited.
- The autonomous company/quality loop (`ren.company.*`) runs background
  ideate-validate-execute cycles and audit/fix/test/docs cycles on registered
  project folders, powered by the headless Google Antigravity CLI (`agy`) with
  the machine's cached Google sign-in. Edits happen on `ren-improve/*` git
  branches with local commits only and are never pushed unless explicitly
  enabled. See docs/AUTO_COMPANY.md.

## Development entry points

See [docs/EVIE_SETUP.md](docs/EVIE_SETUP.md),
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md), and
[docs/XIAOZHI_SETUP.md](docs/XIAOZHI_SETUP.md). The researched Hermes, UFO, and
AIRI design decisions are recorded in
[docs/OPEN_SOURCE_REFERENCE.md](docs/OPEN_SOURCE_REFERENCE.md); the focused
desktop-autonomy and GitHub capability review is in
[docs/GITHUB_AUTONOMY_RESEARCH.md](docs/GITHUB_AUTONOMY_RESEARCH.md).
The memory-system comparison and memory-agent communication contract are in
[docs/MEMORY_AGENT_RESEARCH.md](docs/MEMORY_AGENT_RESEARCH.md).
The OSWorld-V2 fit assessment, computer-use evaluation path, and action-recovery
checkpoint change are in [docs/OSWORLD_V2_ASSESSMENT.md](docs/OSWORLD_V2_ASSESSMENT.md).
The current capability gaps, independent artifact checks, and reliability fixes
are in [docs/ASSISTANT_CAPABILITY_AUDIT.md](docs/ASSISTANT_CAPABILITY_AUDIT.md).
Proactive monitors, Gmail, WhatsApp QR pairing, Codex CLI, and annotation v2 are
documented in
[docs/PROACTIVE_INTEGRATIONS_SETUP.md](docs/PROACTIVE_INTEGRATIONS_SETUP.md).
The continuous Research chain, Memory interest handoff, evidence rules,
opinions, and notification behavior are documented in
[docs/CONTINUOUS_RESEARCH.md](docs/CONTINUOUS_RESEARCH.md).

## Run it

The normal way to start Ren is to double-click `start.bat` in the project
folder. It safely handles Windows PowerShell policy and will not open a second
copy when Ren is already running.

If Windows reports that an Application Control policy blocked Ren, see
[docs/SMART_APP_CONTROL.md](docs/SMART_APP_CONTROL.md). Smart App Control rejects
locally built unsigned binaries and cannot be bypassed by PowerShell's execution
policy switch; Ren will never turn off that machine-wide protection itself.

For first-time setup from PowerShell, run
`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1` once,
then use the same form with `scripts\start-ren.ps1` to launch. Click the
Ren tray icon's right-click menu to open the control center, request separate
codes for Presence, Operator, Memory, and Research, enter each code into its
matching XiaoZhi console agent, then connect all four cards. Press `Win+Shift+R` to talk or interrupt. Press
`F10` to hide/show Ren while Core, Telegram, timers, voice, and Research keep
running quietly. Press `Escape` to clear on-screen annotation overlays.

For private Telegram delivery, double-click `configure-telegram.bat`, paste the
BotFather token into the hidden prompt, and send the displayed one-time `/start`
code to the bot. The token stays in `data/secrets`, outside configuration, logs,
events, and AI context. The paired chat is a two-way phone interface: every
authenticated message is routed to Presence and answered back to that turn. Ren
only sends timer alerts, requested-work summaries, explicitly important Research
answers, and messages you directly asked it to send. Connection, reconnection,
retry, heartbeat, delegation, and routine-research chatter stays silent. Send
`/status` or `/ping` to check that the background service is alive. Incoming
Telegram turns are persisted before dispatch, correlated to an exact Presence
reply, retried after dropped agent turns, and answered with a clear recovery
message instead of going silent. Ren can also send a Telegram voice note; if the
local voice renderer is unavailable, the same reply falls back to text.

To keep Ren available whenever Windows is signed in, double-click
`install-autostart.bat` once. It installs a per-user Scheduled Task with automatic
restart after unexpected exits. Ren remains in the tray when the portrait is
hidden. As with any desktop assistant, Windows must be powered on and the user
session signed in for UI, microphone, and avatar features to operate.

The packaged avatar is the approved transparent half-body portrait, permanently
anchored to the bottom-right of the primary screen. The face, eyes, hair, clothes,
and torso remain one intact source image rendered on a connected deformation mesh,
so nothing can split at a seam. Frame-synchronized local UV deformation keeps both
eyes smoothly tracking the pointer, intentional look targets remain held long enough
to read, and connected eye geometry adds natural single/double blinks and emotional
squint. Independent spring fields move the outer hair, ponytail, earrings, and
sleeve ornaments with different inertia instead of one shared sway. One painted mouth
continuously coarticulates from decoded XiaoZhi playback: its upper and lower lips
separate around a shaded cavity while opening, width, pucker, teeth, and tongue
visibility blend smoothly. XiaoZhi emotions add restrained blush, brow motion,
pout/surprise deformation, cheek-puff deformation, and whole-portrait attention
without emoji glyphs. The window cannot
be dragged and Ren never walks, jumps, glides, or autonomously changes screens.
The avatar and temporary
multi-monitor annotations are visible in ordinary screen recordings.
Annotations support multi-mark scenes, numbered steps, callouts, crosshairs,
freehand paths, per-mark lifetime, and restrained pulse/draw-in motion.
It runs inside Ren Shell, with no separate VTuber application or 3D process.
Local timers and timezone-aware scheduled reminders persist across restarts and
alert through the avatar, Presence, and the paired Telegram chat.
Completed Operator jobs are relayed back to Presence and remain visible in the
Work tab with their result data.

Ren Core learns a local streaming baseline for system-resource telemetry, fuses
approved signals across sources, and creates proactive alerts or bounded
investigation jobs from persistent monitor rules. Gmail and the isolated WhatsApp
sidecar feed new-message signals after opt-in setup; neither automatically replies.
The official Codex CLI can receive scoped coding work in ephemeral
`workspace-write` mode. Before unfamiliar work, Ren can assess a fixed catalog of
local capabilities, install only audited winget package IDs, re-check readiness,
and continue the original job. Ren never accepts a model-supplied installer URL,
package ID, or shell command.

Ren automatically archives completed Presence exchanges locally. Short memory
tracks the active session, medium memory retains episodes and immutable session
transcripts, and long memory retains confirmed durable facts. Retrieval builds a
bounded packet across profile, knowledge, episode, procedure, and commitment
views, plus relevant durable jobs and an explicitly volatile recent desktop
activity provider and the durable cited Research ledger. Stable fact slots preserve contradictions as
supersession lineage; feedback, revision history, and explicit rollback keep
corrections inspectable and reversible. No local generative model is used for
memory. XiaoZhi cloud
memory should remain disabled for all four agents.

Ren has a persistent personality rather than a neutral voice. Her Presence role
introduction defines a warm, witty, gently skeptical character that gives real
opinions and respectfully disagrees with reasons instead of defaulting to
agreement. A seeded bank of twenty durable opinions (`persona.opinion.*` memory
slots) gives her actual tastes from day one, and any of them can be changed
through conversation or cited Research evidence with the full supersession
trail. A deterministic local mood engine drifts with conversation turns, job
outcomes, timers, and research findings, decays toward a calm baseline, and is
exposed through `ren.context.query` so her tone reflects how the day is going
without ever announcing mood state unprompted. No local generative model is used
for personality or mood.

An evidence-preserving growth loop learns direct statements such as “remember
that”, “call me”, and clear preferences. Operator outcomes distinguish checked
workspace outputs from unconfirmed reports; declared artifact checks run before
completion. Repeated evidence reinforces one stable record; changes keep
their supersession history. Ren never changes executable code merely because it
noticed an opportunity. After an explicit user request, authenticated Codex can
edit Ren in an isolated Git worktree, run the Python and .NET validation gates,
apply only the resulting patch, and retain a run ID for clean rollback. Applied
runtime changes take effect after Ren restarts.

The Control Center's **Experience** tab contains a local adult-conversation
preference. It defaults to enabled for the user's self-attested age of 19 and is
protected for the current Windows account. It changes conversational tone only
where the connected XiaoZhi model allows it; it does not grant new browser,
filesystem, system, or network permissions. It does not install or select a
separate local generative model.

