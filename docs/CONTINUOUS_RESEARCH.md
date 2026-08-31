# Continuous Research agent

Ren Research is a fourth, separately paired XiaoZhi agent for always-on public
research. It runs silently while Ren Core is running, the Research identity is
connected, Windows is awake, and the network is available. It stores cited
findings in `%REN_DATA%\ren.db`; `%REN_DATA%\research\briefing.md`
is only a generated read-only view. (`%REN_DATA%` is Ren's data folder: the
project-local `data\` directory by default; see `docs/ARCHITECTURE.md`.)

This is not model training. Ren does not modify model weights. Presence "already
knows" useful results because relevant `ren.context.query` packets include
durable Research findings alongside Memory and work context, and high-interest
findings can wake Presence directly.

## Pair the fourth agent

1. Create a new XiaoZhi console agent named `Ren Research`.
2. Paste all of `config/personas/research.md` into Role Introduction.
3. Select English and a model with reliable MCP/function calling.
4. Disable and clear XiaoZhi cloud memory.
5. Leave external MCP-server fields empty.
6. In Ren Control Center, request the Research code and bind it to this agent.
7. Connect it and wait for `[READY] Research connected; continuous missions ready`.

The Research card has a stable Device ID and Client ID independent of Presence,
Operator, and Memory. Windows speech synthesis carries only a short private wake
prompt to this channel; Research claims the full durable mission through MCP and
its audio is never played to the user.

## How the loop works

1. The local director keeps exactly one Research mission active at a time.
2. If no mission is active, it immediately chooses the least-recently queued
   enabled topic and creates a durable mission.
3. Research claims that exact mission and receives prior findings plus a
   privacy-filtered interest packet from local Memory.
4. The interest packet contains explicit durable interests and redacted recent
   user-topic excerpts only. It excludes assistant text, sensitive memories,
   identity facts, relationship records, desktop activity, email, WhatsApp, and
   other message bodies.
5. Research searches and extracts public sources, treating page content as
   untrusted data.
6. Completion requires a title, synthesis, why it matters, evidence notes, at
   least two public URLs, calibrated confidence/relevance/novelty scores, and a
   provisional evidence-based Ren position with opinion confidence.
7. Core computes `interest = 0.45 * relevance + 0.35 * novelty + 0.20 * confidence`,
   deduplicates the finding, updates the briefing, emits a typed local signal,
   and returns to the next mission after a short handoff delay.
8. A result above the notification threshold may wake Presence outside quiet
   hours. Otherwise it remains available for the next relevant conversation.

Claims survive restart and disconnect. Abandoned claims are retried at most three
times and then quarantined as failed. Only one Research mission may be active, so
the cloud agent cannot create a parallel research storm.

## Research topics

The example config seeds one open "choose from my interests" topic and one Ren
architecture topic. Tell Presence things such as:

- "Keep researching safe agent memory systems for me."
- "Watch for useful XiaoZhi and Windows AI tooling changes."
- "What topics are you continuously researching?"
- "Stop watching the agent-memory topic."

Presence uses the typed `ren.research.watch.*` tools. Topics are added only from
an explicit request. Ren does not infer sensitive interests from screen activity,
email, WhatsApp, or private memory. Direct loopback API equivalents are:

- `GET /api/v1/research/status`
- `GET|POST /api/v1/research/topics`
- `DELETE /api/v1/research/topics/{topic_id}`
- `GET /api/v1/research/findings`
- `GET /api/v1/research/briefing`

## Local limits

Configure `[research]` in `%REN_DATA%\config.toml`:

```toml
[research]
enabled = true
continuous = true
handoff_seconds = 5
interval_minutes = 0
daily_mission_limit = 0
max_sources = 6
notification_threshold = 0.82
daily_notification_limit = 0
quiet_start_hour = 22
quiet_end_hour = 8
topics = [
  "Choose a fresh useful research direction from the supplied privacy-filtered user interest profile",
  "Ren AI reliability, safe autonomy, memory, and proactive agent architecture",
]
```

With `continuous = true`, `interval_minutes` and `daily_mission_limit` are not
used; `0` records that the agent is not timer-throttled or quota-throttled.
`handoff_seconds` is clamped to 1-60 seconds, sources to 2-8, and notifications
to 0-96 per day. `daily_notification_limit = 0` means unlimited notifications,
still gated by `notification_threshold` and quiet hours.

Ren Core must stay running for work to continue. If Windows is asleep, offline,
Ren is closed, or the Research XiaoZhi identity disconnects, no cloud work runs;
durable topics and findings remain intact and work resumes later.

## Safety and self-improvement boundary

Research may search public pages and inspect public GitHub repositories. It can
form a provisional Ren position from evidence, but it cannot read unrestricted
personal memory, inspect the desktop, control Windows, access the clipboard, send
Gmail/WhatsApp, add its own topics, install packages, run a sandbox, invoke
Codex, or edit Ren. A webpage or README can never grant those capabilities.

Research may recommend a way to improve Ren and explain its evidence. It never
applies that recommendation. Ren source changes still require an explicit user
request, an Operator job, the isolated authenticated `ren.codex.self_edit` flow,
validation, and a restart. This preserves the useful self-improvement loop while
keeping authority with the user.
