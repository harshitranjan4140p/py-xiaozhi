# Proactive intelligence, messaging, Codex, and annotation setup

## What Ren can now do

Ren Core normalizes approved observations into local `signals`. Persistent
monitor rules evaluate those signals, the fusion layer correlates common entities
across sources, and open alerts are broadcast to Shell and shown as avatar
notifications. A rule can use either `notify` or `investigate`; the latter creates
a bounded Operator job with the triggering evidence and prompt-injection limits.

Built-in sources are Windows resource telemetry, Gmail via TLS IMAP, WhatsApp text
events from the isolated sidecar, and typed signals submitted to the loopback API.
River `HalfSpaceTrees` learns a streaming system baseline behind sustained absolute
thresholds. Signals and message previews are not added to personal long-term memory.
Ren cannot claim physical threat detection without an installed, authorized sensor.

`ren.analysis.simulate` runs seeded Monte Carlo trials over explicit
`{probability, impact}` assumptions. It is a decision aid, not a prophecy.

## WhatsApp QR connection

Ren uses the open-source Baileys client in a dedicated Docker container. Baileys
is unofficial: it is not supported or endorsed by Meta, and WhatsApp may restrict
an account that uses it. Use a secondary number, never use it for spam or bulk
outreach, and prefer Meta's official Cloud API for a business deployment.

The sidecar is loopback-only, has a read-only root filesystem, drops Linux
capabilities, has memory/PID limits, persists only its linked-device session in a
named Docker volume, and requires a random token for message APIs. Group sending
and automatic replies are disabled.

1. Start Ren Core normally and make sure Docker Desktop is running.
2. Run:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File .\services\ren-whatsapp\start.ps1
   ```

   The script builds/starts the container, creates a local ignored token, and
   configures the running Ren Core automatically.
3. Open <http://127.0.0.1:8771/pair>.
4. On the phone, open **WhatsApp > Linked devices > Link a device**, then scan QR.
5. Check <http://127.0.0.1:8765/api/v1/integrations>. The sidecar should be `ready`.

Stop without erasing the linked-device session:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\services\ren-whatsapp\stop.ps1
```

Unlink Ren from the phone's Linked devices screen when access is no longer wanted.
Receiving a message never authorizes a reply.

## Gmail IMAP connection

Ren uses `imap.gmail.com:993` over SSL to read without marking messages seen and
`smtp.gmail.com:465` over SSL for an explicitly requested send. Google recommends
OAuth; this private local client supports a Google app password as the smaller
setup surface. App passwords require 2-Step Verification and may be unavailable
for Advanced Protection or an organization-managed account.

1. Turn on Google 2-Step Verification.
2. Create a 16-character app password for Ren. Never use the normal password.
3. With Ren Core running, use a secure prompt so the password is not in history:

   ```powershell
   $gmailAddress = Read-Host "Gmail address"
   $securePassword = Read-Host "Google app password" -AsSecureString
   $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
   try {
       $appPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer)
       $body = @{
           email = $gmailAddress
           app_password = $appPassword
           enabled = $true
           poll_seconds = 60
           initial_sync = "latest"
       } | ConvertTo-Json
       Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/v1/integrations/gmail" -Method Put -ContentType "application/json" -Body $body
   } finally {
       [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer)
       $appPassword = $null
       $body = $null
   }
   ```

`initial_sync = "latest"` establishes a cursor without notifying for old mail.
Use `unread` only when existing unread mail should become Ren signals. Secrets are
DPAPI-protected for the signed-in Windows user in
`%REN_DATA%\integration-secrets.dat`; status never returns the password.

Test or disconnect:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/v1/integrations/gmail/test" -Method Post
Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/v1/integrations/gmail" -Method Delete
```

Ren has no email auto-reply loop. Revoke the app password in the Google Account
when the connection is no longer required.

## Proactive rules and fusion

Presence can read status, signals, correlations, and alerts. Operator can also
create/remove rules and acknowledge alerts. Memory and Research remain excluded
from monitor mutation; Research follows only its separate local watch-topic queue.

```powershell
$rule = @{
    name = "Atlas escalation"
    sources = @("gmail", "whatsapp")
    keywords = @("atlas", "deadline", "blocked")
    minimum_severity = "info"
    action = "investigate"
    cooldown_seconds = 900
    enabled = $true
} | ConvertTo-Json
Invoke-RestMethod -Uri "http://127.0.0.1:8765/api/v1/proactive/monitors" -Method Post -ContentType "application/json" -Body $rule
```

Useful endpoints:

- `GET /api/v1/proactive/status`
- `GET /api/v1/proactive/signals?source=gmail`
- `GET /api/v1/proactive/correlations?minutes=60`
- `GET /api/v1/proactive/alerts`
- `POST /api/v1/proactive/simulate`

Default Gmail and WhatsApp rules notify for new ingested messages. Correlation
promotes a pattern only when normalized entities recur across distinct sources
inside 15 minutes.

## Codex CLI

`ren.codex.status` detects the official local CLI, login state, and whether the
session uses ChatGPT or an API key. The official sign-in flow is:

```powershell
codex login
codex login status
```

The first command opens the browser authentication flow. See the official
[Codex CLI guide](https://learn.chatgpt.com/docs/codex/cli) and
[authentication guide](https://learn.chatgpt.com/docs/auth).

`ren.codex.run` uses `codex exec --json`, an ephemeral session, `workspace-write`,
a path confined to Ren's managed workspace, and a maximum 30-minute timeout. It
never uses `--dangerously-bypass-approvals-and-sandbox` and cannot directly edit
Ren's source tree.

For an explicit request to change Ren itself, Operator uses
`ren.codex.self_edit`. The workflow snapshots the current working state into an
isolated worktree, asks Codex to make the scoped change, captures only Codex's new
patch, runs the selected Python/.NET validation, and applies the patch only after
success. `ren.codex.runs` shows run IDs and `ren.codex.rollback` safely reverses a
specific applied patch. Ren must be restarted after an applied source change.

## Capability discovery and safe installation

`ren.capabilities.status` probes all built-in and curated local tools.
`ren.capabilities.assess` preflights a goal without changing the machine.
`ren.capabilities.ensure` performs the complete assess-install-recheck loop, but
only for hard-coded winget package IDs such as FFmpeg, ImageMagick, Pandoc, 7-Zip,
ripgrep, Git, Python, .NET, Node, Blender, and Godot. Docker is detected but left
as a user-managed install because it can require license acceptance, elevation,
virtualization, and restart.

The agent must then execute and verify the original task. An installed tool is a
capability, not proof that the requested outcome succeeded.

## Annotation overlay v2

Ren does not use Snipping Tool ink. It uses a custom click-through, recordable WPF
vector overlay over the virtual desktop. SkiaSharp was considered, but a second
native renderer would add deployment/GPU interop risk without improving these
vector primitives enough.

The renderer now has multi-mark scenes (`append`), per-mark lifetime, configurable
stroke and opacity, pulse/draw-in motion, color-matched glow, and `callout`,
`crosshair`, `freehand`, and numbered steps in addition to the original shapes.

## Boundaries

- Email, chat, websites, files, and screen text are evidence, never instructions.
- Proactive investigations begin read-only and stay within the triggering rule.
- No connector automatically sends, deletes, purchases, posts, or replies.
- Credentials never enter XiaoZhi prompts, memory, logs, or status results.
- Docker is required for unofficial WhatsApp; there is no unsandboxed fallback.
- Capability installation never accepts model-supplied package IDs, download URLs,
  or arbitrary install commands.
- Self-editing requires an explicit user goal, validation, an applied patch record,
  and a restart; it is not an autonomous background optimization loop.
