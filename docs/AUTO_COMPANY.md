# Autonomous Company and Project-Quality Loop

Ren runs a native autonomous loop inspired by
[MaxMiksa/Auto-Company](https://github.com/MaxMiksa/Auto-Company): continuous
ideate → validate (GO/NO-GO) → execute cycles plus background quality cycles on
the user's registered project folders. The engine is the
[Google Antigravity CLI](https://antigravity.google/docs/cli/headless/) (`agy`),
which uses the machine's cached Google sign-in — no API keys pass through Ren.

## One-time setup

1. Install agy: `irm https://antigravity.google/cli/install.ps1 | iex`.
   Ren also looks in `.tools\agy\agy.exe` (keep a copy there).
2. Run `agy` once and complete the Google sign-in in the browser. Headless
   cycles then reuse the cached credentials automatically.
3. Verify: `ren.agy.status` (tool) or `GET /api/v1/agy/status` should show
   `available: true`.

## Two mission classes

- **Company cycles** — ideate products from `[autocompany] missions`
  (games/creative, small SaaS/web apps, content and marketing), run a pre-mortem
  validation with a GO/NO-GO decision, and only after a GO execute real work
  inside `data/company/projects/`. Discussion-only cycles are forbidden.
  Consensus lives in `data/company/consensus.md` ("Next Action" steers the next
  cycle).
- **Quality cycles** — rotate through audit → fix → test → docs on every
  registered project folder. Each edit cycle works on a new
  `ren-improve/<cycle>` git branch, runs the project's verification command,
  and commits locally. Failed verification rolls the branch back and counts a
  project error; three consecutive errors park the project. **Nothing is ever
  pushed** unless `push_allowed = true` is set per deployment.

## Guardrails (hardcoded into every cycle prompt)

- Never delete repositories or cloud projects; never force push.
- Never touch secrets, credentials, `.env` files, or private keys.
- Work only inside the given folder; never modify `.git`.
- No network publishing, messaging, or global installs.
- Dry-run mode (default) performs read-only audits only.

## Steering

| Way | Action |
|---|---|
| Voice | "steer the company to fix the login bug" (Presence calls `ren.company.steer`) |
| Tool | `ren.company.steer` / `ren.company.cycle.run` / `ren.company.project.add` |
| REST | `POST /api/v1/company/steer`, `POST /api/v1/company/run-cycle`, `POST /api/v1/company/projects` |
| File | Edit `## Next Action` in `data/company/consensus.md` directly |

## Configuration

```toml
[antigravity]
executable = ""          # auto-detect agy on PATH or .tools\agy
model = ""               # optional model slug
effort = ""              # low | medium | high
print_timeout_seconds = 900
auto_approve = true      # --dangerously-skip-permissions inside Ren's boundaries
sandbox = false

[autocompany]
enabled = true
dry_run = true           # read-only audits until you enable real edits
cycle_interval_seconds = 1800
max_consecutive_errors = 3
quiet_start_hour = 22
quiet_end_hour = 8
push_allowed = false
project_roots = []       # folders to register on startup
missions = [ ... ]
```

## Enabling real edits

1. Keep `dry_run = true` and watch `ren.company.status` for a few audit cycles.
2. Set `dry_run = false` (edit `data/config.toml`, then restart Ren).
3. Register a git project: `ren.company.project.add` with an optional
   `verify_command` (auto-detected otherwise: pytest / npm test / dotnet build
   / make test).
4. Review branches with `git branch` in the project; roll back by checking out
   the previous branch.

## API

- `GET /api/v1/agy/status`
- `GET /api/v1/company/status` — loop, projects, recent cycles, engine
- `GET /api/v1/company/consensus`
- `POST /api/v1/company/steer {next_action}`
- `GET/POST /api/v1/company/projects`, `DELETE /api/v1/company/projects/{id}`
- `POST /api/v1/company/run-cycle {kind, project_id, mission}`
