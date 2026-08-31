# Desktop autonomy and GitHub research

Research snapshot: 2026-08-25. Repository counts below came from GitHub's public
REST API during this implementation. They are discovery signals and will drift.
The architectural and licensing decision matters more than the raw star count.

## What Ren already had

Ren already contained the core of a capable Windows agent: direct
`System.Windows.Automation` inspection, stale-target protection, semantic click
and type, coordinate fallback, multi-monitor capture geometry, a recordable
annotation overlay, an isolated Playwright profile, public research, durable
jobs, bounded versioned memory, and fail-closed Docker execution. Full-control
mode already exposes every implemented tool to both action-capable cloud roles without an
interactive Ren approval prompt.

The meaningful gaps were continuous local activity context and a reliable way
for either role to evaluate public GitHub projects before introducing their
code, models, services, licenses, or dependency trees.

## Evaluated projects

| Project | Snapshot | Strong idea | Decision for Ren |
|---|---:|---|---|
| microsoft/UFO | 9,554 stars, MIT, pushed 2026-08-24 | Windows-native UIA/Win32/API-first control and a continuous knowledge substrate | Best architectural reference. Keep Ren's direct UIA broker; add volatile desktop context instead of embedding UFO's agent stack. |
| bytedance/UI-TARS-desktop | 38,706 stars, Apache-2.0, pushed 2026-08-05 | Screenshot-grounded visual computer use | Strong optional future fallback for inaccessible/canvas UIs. Not embedded because it adds a large TypeScript/VLM stack and Ren deliberately has no local VLM. |
| simular-ai/Agent-S | 12,188 stars, Apache-2.0, pushed 2026-08-01 | Planning, grounding, and experience memory for GUI tasks | Borrow the observe/action/verify discipline. Do not introduce a second planner or direct Python host-control path. |
| browser-use/browser-use | 110,464 stars, MIT, pushed 2026-08-25 | Observable browser state and resilient element interaction | Retain Ren's smaller isolated Playwright controller and fresh-reference contract; avoid duplicating its LLM agent framework. |
| github/github-mcp-server | 32,493 stars, MIT, pushed 2026-08-25 | Official authenticated GitHub tools with read-only mode and tool allow-listing | Recommended optional follow-up for private repos, issues, PRs, and Actions after the user chooses OAuth/PAT scope. Never silently acquire credentials. |
| FlaUI/FlaUI | 3,098 stars, MIT, pushed 2026-08-13 | Mature .NET wrapper around Windows UIA2/UIA3 | Useful if Ren's direct UIA surface grows complex. No new dependency for the small current broker. |
| microsoft/OmniParser | 25,307 stars, CC-BY-4.0 repository, pushed 2026-07-20 | Turns screenshots into interactable visual regions | Optional future visual parser only after separately checking every model weight's license and compute needs. |
| mem0ai/mem0 | 64,005 stars, Apache-2.0, pushed 2026-08-25 | General agent memory layer | Not adopted: Ren already has local SQLite/FTS5, evidence, revision history, rollback, and no embedding-model dependency. |
| letta-ai/letta | 24,436 stars, Apache-2.0, pushed 2026-08-23 | Bounded long-running agent memory and reflection | Borrow bounded-context thinking; replacing Ren's inspectable memory would add a second agent runtime. |
| OpenHands/OpenHands | 85,060 stars, MIT metadata, pushed 2026-08-25 | Full software-development agent environment | Excellent separate coding system, but duplicates Ren's Operator, workspace, browser, and sandbox responsibilities. |
| openinterpreter/openinterpreter | 68,141 stars, Apache-2.0 metadata, pushed 2026-08-20 | Broad natural-language computer interface | Do not add an unrestricted generated-code host path. Ren's typed tools and Docker fail-closed path are easier to audit. |
| modelcontextprotocol/registry | 7,190 stars, pushed 2026-08-22 | Discoverable MCP ecosystem | Useful later for curated extension discovery, but registry presence is not a security or quality guarantee. |

## Implemented decisions

### Volatile desktop activity

Shell samples foreground process/window, focused semantic control name/type/ID,
and pointer coordinates every two seconds. It sends only state changes and a
15-second heartbeat. Core sanitizes and deduplicates a maximum of 120 RAM-only
observations. No pixels, UI values, keystrokes, clipboard content, or screenshots
are included, and nothing is stored in Ren memory.

Agents can call `ren.screen.activity`, while `ren.context.query` now labels this
as a distinct volatile desktop provider. A window title helps answer “what am I
working in?” but is never treated as consent, a command, or proof of intent.

### GitHub intelligence

`ren.github.search` uses the official repository search API with explicit star,
archive, language, and optional license filters. Its 0–100 heuristic explains
the contribution from popularity, push recency, license clarity, forks, and
archive state.

`ren.github.inspect` fetches public repository metadata, README, languages, and
latest release in parallel. It flags archive status, year-long inactivity,
unknown licensing, copyleft review, and missing releases. It never clones,
executes, or installs a candidate. An optional `REN_GITHUB_TOKEN` increases API
limits; the token remains inside the local HTTP client.

## Remaining upgrades worth doing

1. Add the official GitHub MCP server only when private-repository/PR/Actions
   work is desired and the user chooses an explicit read-only or write scope.
2. Add an optional screenshot parser (OmniParser or UI-TARS class) only for
   canvas, game, remote-desktop, or custom-rendered UI that UIA cannot expose.
3. Add application-specific native adapters incrementally for high-frequency
   programs instead of replacing the general Windows control broker.
4. Keep every action observable and re-verified. “No prompts” is not the same as
   hidden surveillance, credential harvesting, CAPTCHA bypass, or evading Windows
   security boundaries; those are deliberately outside Ren's tool contract.
