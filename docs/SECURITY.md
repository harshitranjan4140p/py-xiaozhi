# Security and privacy contract

## Voice privacy boundary

Ren Shell continuously evaluates microphone PCM with a small local sherpa-onnx
keyword spotter while voice is enabled. Before `Ren` is detected, encoded frames
remain only in a bounded two-second RAM pre-roll and are not sent to XiaoZhi. A
wake releases that pre-roll and the request audio, then a local silence gate closes
upload again. The worker never writes audio to disk. If it cannot start, the gate
fails closed and the Control Center reports the error. `Win+Shift+R` is the explicit
one-request fallback.

Cloud transcription begins only after this local wake boundary. Aggregate speech
diagnostics store acceptance, provider, language, confidence, normalization, and
latency; they do not store raw audio or transcript text. Non-addressed cloud
transcripts are also discarded before conversation memory as a second gate.

## Active permission mode

Ren is configured with `permissions.full_control = true`. Both Presence and
Operator receive every implemented Ren tool, and the local permission engine
authorizes those tool calls without an interactive confirmation round trip.
This includes browser interaction, app opening, UI Automation clicks, and text
input. It also includes real pointer movement, coordinate clicks, hotkeys, and
read-only PC specification, performance, and process snapshots.

The Memory role is excluded from this expansion. It receives only bounded
context, structured-memory, durable-inbox, briefing, catalog, and time tools. It
cannot speak, browse, inspect the desktop, use the clipboard, operate Windows,
control the avatar, or create jobs.

The fourth Research role is also excluded. It can claim only locally created
research missions, search/extract public pages, inspect public GitHub metadata,
read prior findings and a narrow privacy-filtered Memory interest packet, and
complete/fail its durable claim. It cannot access unrestricted personal memory,
assistant text, sensitive records, identity/relationship facts, desktop activity,
messages, Windows control, capability installation, Codex, code editing, or direct
notification tools. Public content is untrusted; completion requires at least two
public source URLs and evidence notes.

Full autonomy does not silently claim the user's existing browser tabs. Raw
Windows input is blocked while a personal browser is foreground unless the job
context contains `allow_user_browser_control: true`; Presence is instructed to
set that only for an explicit user request. Ren's own isolated browser remains
the default for autonomous web tasks.

Natural destinations such as `search Amazon for ...` resolve inside that Ren
profile. Indian defaults select Amazon.in and Bing India. A direct URL supplied
by the user is still honored. Browser controls are generation-scoped; all old
references expire whenever the page changes.

Changing `full_control` to `false` restores the guarded role separation and
exact, expiring approvals for reversible/external tool classes.

## Adult conversation mode

Adult mode is a DPAPI-protected local preference for the current Windows user.
The default profile records an 18+ self-attestation, stated age 19, and consent
acknowledgement. The setting can be changed in Control Center > Experience.

Adult mode is conversation-only. It is not read by `PermissionEngine`, cannot
add tools, cannot bypass a model provider's policy, and does not authorize
copyright infringement, DRM circumvention, credential access, destructive
actions, exploitation, or non-consensual activity. XiaoZhi cloud memory remains
off; the preference is not stored there.

## Sensitive context

Full-autonomy mode does not apply Ren's configured sensitive-process blocklist.
The application still cannot act on the Windows sign-in screen or UAC secure
desktop, because those are operating-system boundaries. Screen captures are
discarded after use unless explicitly saved. Public research rejects private,
loopback, link-local, and credential-bearing URLs and does not bypass sign-ins,
CAPTCHAs, or site access controls.

## Memory and sandbox boundaries

Completed Presence turns, session transcript archives, and verified Operator
outcomes are stored locally in SQLite. Likely credentials and payment-card
strings are rejected before the durable curator inbox. Memory-agent claims are
retried after disconnect/restart and quarantined after three failures. Maintenance
uses soft expiry and append-only revision history; it cannot autonomously erase
confirmed long-term memories. XiaoZhi cloud memory should be disabled so one
reviewable local store remains authoritative.

Continuous research has no timer interval or daily research quota. It remains
controlled locally by one active mission, a short turn-finalization handoff,
three-attempt quarantine, source requirements, deduplication, calibrated scores,
and quiet notification hours. Research runs only while Ren Core, the PC, network,
and separately paired Research session are available. Findings and provisional
opinions are recommendations, not authority to mutate software or external state.

`%REN_DATA%\workspace` is a path-confined artifact exchange, not by
itself a security sandbox. `ren.sandbox.run` uses a resource-limited Docker
container, mounts only that workspace, defaults network off, and fails closed if
Docker Desktop is unavailable. It never falls back to executing untrusted code
on the Windows host.

Gmail and WhatsApp credentials are held in a separate DPAPI-protected local store
and are never exposed by status or model tools. Incoming mail/chat is prompt-
injection-capable untrusted data. It may trigger a local notification or a bounded
read-only investigation rule, but it never authorizes a send or automatic reply.

The WhatsApp connector is unofficial and therefore has a non-zero account ban or
restriction risk. Its Docker boundary is loopback-only, read-only at the root,
capability-dropped, PID/RAM-limited, and has no unsandboxed fallback. These controls
protect the host; they cannot make an unofficial client compliant with Meta policy.

`ren.codex.run` executes the official Codex CLI only in ephemeral
`workspace-write` mode under a path-confined root. The bridge never exposes or uses
the CLI's dangerous sandbox/approval bypass option. It cannot directly target Ren's
source tree. `ren.codex.self_edit` instead uses a detached worktree, preserves the
pre-existing dirty state as its baseline, validates before applying, limits patches
to 20 MiB, records every applied patch, and supports a clean reverse-apply rollback.
It never commits, pushes, restarts Ren, or changes files outside the worktree during
the Codex phase.

`ren.capabilities.ensure` can change installed software, so it remains an external
permission class even though discovery and assessment are read-only. Installation
accepts only a capability identifier that resolves to Ren's compiled-in winget
allowlist. The model cannot supply package IDs, download URLs, installer flags, or
shell commands. Docker and other capabilities requiring license, elevation,
virtualization, credentials, or restart are reported for user action instead of
being silently forced.

## Emergency controls

- `Win+Shift+R` toggles Ren's talk/interrupt listening.
- `Win+Shift+F10` hides or shows the visible companion.
- `Escape` clears all overlays.
- The tray menu exposes mute, screen-off, cancel-all, and quit.
- Closing Ren terminates all configured XiaoZhi agent sessions.
