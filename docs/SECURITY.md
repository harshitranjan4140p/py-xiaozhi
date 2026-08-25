# Security and privacy contract

## Active permission mode

Ren is configured with `permissions.full_control = true`. Both Presence and
Operator receive every implemented Ren tool, and the local permission engine
authorizes those tool calls without an interactive confirmation round trip.
This includes browser interaction, app opening, UI Automation clicks, and text
input. It also includes real pointer movement, coordinate clicks, hotkeys, and
read-only PC specification, performance, and process snapshots.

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

Completed Presence turns and session transcript archives are stored locally in
SQLite. Likely credentials and payment-card strings are rejected. Maintenance
uses soft expiry and append-only revision history; it cannot autonomously erase
confirmed long-term memories. XiaoZhi cloud memory should be disabled so one
reviewable local store remains authoritative.

`%LOCALAPPDATA%\Ren\workspace` is a path-confined artifact exchange, not by
itself a security sandbox. `ren.sandbox.run` uses a resource-limited Docker
container, mounts only that workspace, defaults network off, and fails closed if
Docker Desktop is unavailable. It never falls back to executing untrusted code
on the Windows host.

## Emergency controls

- `Win+Shift+R` toggles Ren's visible companion.
- `Escape` clears all overlays.
- The tray menu exposes mute, screen-off, cancel-all, and quit.
- Closing Ren terminates both XiaoZhi sessions.
