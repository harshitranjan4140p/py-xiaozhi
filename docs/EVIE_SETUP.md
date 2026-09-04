# Ren embodied companion setup

Ren is an original desktop companion inspired by the *kind* of experience you
described: a persistent conversational presence, a silent capable Operator,
screen awareness, visible pointing, durable memory, and controlled web work.
It does not copy a film character's artwork or voice.

## What is already built

- The approved transparent large-ponytail half-body portrait, fixed flush to the
  bottom-right of the primary screen.
- A seam-safe connected portrait mesh with frame-synchronized pointer gaze,
  procedural blinking, independent spring-damped hair/accessory motion, idle
  breathing, subtle talking motion, one continuously coarticulated PCM-deformed
  painted mouth, and cloud-emotion brow/cheek deformation. Speaking glow and symbolic
  heart/star reactions are disabled.
- Recorded multi-monitor rectangles, circles, arrows, underlines, labels, and
  spotlights for pointing without moving the portrait.
- Continuous XiaoZhi voice plus four separately paired Presence, Operator,
  Memory, and Research agents.
- A visible isolated Edge/Chrome profile for browser jobs.
- Free no-key web search, public-page extraction, and multi-source research.
- Local three-tier SQLite/FTS5 memory with automatic conversation capture,
  session archives, protected long-term facts, and revision history.
- A managed artifact workspace and optional real Docker sandbox that fails
  closed instead of executing code on the host.
- Persistent local timers with sound, a long-lived visible alert, cancellation,
  and optional Presence speech.
- No local LLM, full-speech ASR, vision model, or image model runs while Ren is in
  use.

## First-time installation

1. Install Python 3.12, the current .NET Desktop Runtime/SDK used by the
   project, and Microsoft Edge. Edge is already present on normal Windows 11
   installations.
2. Open `D:\Ren Ai` in File Explorer.
3. Run this once in PowerShell:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File "D:\Ren Ai\scripts\setup.ps1"
   ```

4. After setup, normally start Ren by double-clicking `D:\Ren Ai\start.bat`.
   A second launch reveals the existing control center instead of starting a
   duplicate copy.

## Configure the four XiaoZhi agents

Create four different console agents. All cloud-memory switches should be off,
and any existing cloud memory should be cleared. Current conversation context
still works; durable facts are saved in Ren's local, reviewable memory instead.

### Presence

1. Name it `Ren`.
2. Select English and an English voice you like.
3. Choose a free model that supports device MCP/function tools.
4. Paste all of `D:\Ren Ai\config\personas\presence.md` into Role Introduction.
5. Set memory to `No memory`/`Disabled` and clear old memory.
6. Leave external MCP-server fields empty.

### Operator

1. Name it `Ren Operator`.
2. Select English. Its voice does not play through Ren.
3. Choose a free model with device MCP/function tools.
4. Paste all of `D:\Ren Ai\config\personas\operator.md` into Role Introduction.
5. Disable and clear memory.
6. Leave external MCP-server fields empty.

### Memory

1. Name it `Ren Memory`.
2. Select English. Its voice does not play through Ren.
3. Choose a model with reliable device MCP/function tools.
4. Paste all of `D:\Ren Ai\config\personas\memory.md` into Role Introduction.
5. Disable and clear memory.
6. Leave external MCP-server fields empty.

### Research

1. Name it `Ren Research`.
2. Select English. Its voice does not play through Ren.
3. Choose a model with reliable device MCP/function tools.
4. Paste all of `D:\Ren Ai\config\personas\research.md` into Role Introduction.
5. Disable and clear memory.
6. Leave external MCP-server fields empty.

### Pairing

1. Start Ren, right-click the Ren tray icon, and select **Settings and
   connections**. The character itself no longer opens controls.
2. Request a Presence code and enter that six-digit code in the Presence
   agent's XiaoZhi console page.
3. Request a different Operator code and bind it to the Operator agent.
4. Request a third Memory code and bind it to the Ren Memory agent.
5. Request a fourth Research code and bind it to the Ren Research agent.
6. Wait for Presence to show `[ONLINE]`, Operator to show `[READY] Operator
   connected; background tools ready`. The cards also show vision readiness
   and Memory to show `[READY] Memory connected; curation tools ready`. The
   Research card must show `[READY] Research connected; continuous missions ready`.
   The cards also show the number/name of verified MCP tool calls. Do not reset an identity
   just to reconnect; Reset intentionally creates a new device and therefore
   needs a new six-digit code.

Whenever the local role files change, copy and paste all four role introductions
again in the console, save all four agents, and reconnect them. Pairing does not
automatically update a console agent's role introduction.

This build changes Operator dispatch to a finalized manual turn followed by
`ren.jobs.claim`, so updating the Operator introduction is mandatory. If it is
still old, the Work tab now reports that Operator received the handoff but did
not call `ren.jobs.claim`, instead of leaving the job stuck in `running`.

If both existing cards already show the statuses above, keep their current
pairings. You do not need new six-digit codes after an application update. Paste
the latest role introductions, save in the XiaoZhi console, then use Disconnect
and Connect once so each cloud session reloads the saved role.

## Built-in fixed half-body 2D mode

There is no separate VTuber application to install. Ren uses the approved
transparent half-body art and stays attached to the primary screen's bottom-right
edge. The window cannot be dragged and there is no walking, jumping, ragdoll, or
automatic monitor movement.

- Right-click the Ren tray icon and select **Settings and connections** to open
  controls. The character itself never opens a settings box.
- Voice starts automatically when Presence is connected. Press `Win+Shift+R`
  to pause/resume listening or interrupt a reply.
- Press `Win+Shift+F10` to hide/show Ren globally. Press `Escape` to clear
  on-screen annotation overlays.
- Decoded XiaoZhi PCM continuously blends the opening, width, and pucker of one
  painted mouth. The same upper/lower lip artwork separates around a shaded mouth
  cavity with restrained teeth/tongue detail, so the character never changes to a
  different painted mouth.
- XiaoZhi emotion events drive real mouth choices, eyelid squint, brow motion,
  restrained blush, cheek-puff deformation, and small whole-portrait tilts. No
  heart, star, punctuation, or
  other symbolic reaction glyph is rendered.
- The face, eyes, hair, shoulders, and clothes remain one intact source texture.
  A connected WPF mesh changes local geometry and texture coordinates: both eyes
  follow the pointer with damping, a dead zone, and natural blinks, while the outer
  hair, ponytail, earrings, and sleeve ornaments use independent springs over a
  subtle left-to-right breeze. Intentional `look` and `point` targets remain held
  instead of being immediately overwritten by cursor tracking. There are no
  independently moving portrait cutouts, so these effects cannot expose seams.
- Idle breathing always runs. Talking adds a sub-pixel connected head/upper-torso
  motion and remains synchronized until the Windows playback buffer actually
  drains, preventing the final words from being cut off.
- Use `ren.avatar.point` for gaze plus a visible box/circle, or
  `ren.overlay.show` directly for rectangles, circles, arrows, underlines, labels,
  and spotlights anywhere on either monitor.
- The avatar and temporary annotations are included in normal desktop recordings.
  Hide/show and settings remain available from the tray.

The exact selected reference is
`assets\2d\reference\ren-halfbody-final-concept.png`. The transparent master and
runtime resources live in `src\Ren.Shell\Assets\AvatarHalfBody`; the reproducible
mouth preparation tool lives in `tools\avatar\prepare_deformable_mouth.py`.

Visual analysis defaults to a single combined image containing every connected
monitor. The capture reports each monitor's bounds, the virtual-desktop origin,
and any downscaling factor so boxes and pointing coordinates remain correct on
left-hand or vertically arranged monitors.

The runtime decodes one 1024x1536 portrait and one tiny mouth texture, keeping
the texture budget below three million decoded pixels.

### Voice diagnostics

Open the **Voice** tab in Ren Control Center. Ren prefers `PD100X` for both
input and output and remembers any device choices you apply there. Confirm that:

- the active microphone and speaker both contain `PD100X`;
- the live microphone bar moves while you speak;
- captured, sent, and XiaoZhi-forwarded frame counts keep increasing;
- the dropped count stays at zero while Presence says `[LISTENING]`;
- echo cancellation says active if you want natural interruption.

If the bar does not move, refresh the device list and open Windows microphone
permissions from the same tab. If the local bridge or Ren Core reconnects, the
voice path now retries automatically and restores the XiaoZhi listening state.
Normal XiaoZhi connection closures are handled as reconnects and no longer tear
down Ren's local microphone WebSocket after the first utterance.

Ren does not apply an Indian-accent voice transform or run a second full-speech
recognizer. A small local sherpa-onnx keyword spotter listens only for `Ren`; it
keeps a two-second RAM-only pre-roll and releases audio to the existing XiaoZhi
transcription route only after a wake. Indian English, Hindi, and Hinglish routing,
explicit vocabulary aliases, language/confidence metadata, and aggregate WER
evaluation are handled by Ren Core.

### Optional archived 3D experiment

The earlier VRM experiment is retained under `assets\3d`, `artifacts\3d`, and
`src\Ren.Avatar3D` for reference, but it is disabled and is not included in the
normal application package.

## Browser and research setup

No API key, signup, or offline model is needed.

1. Ask Presence for an online task, such as “research three reliable sources on
   this and summarize them.” Presence delegates it to Operator.
2. For ordinary research, Operator uses DuckDuckGo with Bing fallback and
   Scrapling adaptive extraction to read public pages without opening a browser
   window. It does not bypass sign-ins, CAPTCHAs, or access controls.
3. For interactive work, Operator opens a visible isolated Edge profile stored
   under `%REN_DATA%\browser-profile`. Sign into sites in that window
   only if you want Ren's isolated browser to retain that session.
4. Full autonomy is enabled: navigation, browser clicks, form filling, Back,
   app opening, and Windows input run immediately without an approval prompt.
5. Ren does not take over an already-open personal browser tab by default.
   Presence must create a job with `allow_user_browser_control: true`, and may
   do that only when your spoken request explicitly identifies the current tab.
6. Ren records these actions locally. It runs with the permissions of your
   signed-in Windows account; Windows secure-desktop/UAC boundaries still apply.

India defaults are explicit configuration: `en-IN`, `Asia/Kolkata`, INR, and
Indian service endpoints. For example, "open Amazon and search for a mechanical
keyboard" opens a visible Amazon.in results page directly. Operator then takes a
fresh page snapshot and verifies the URL/title/results before completing. Exact
URLs and explicit foreign-region requests override the defaults.

## Memory, workspace, and sandbox

Ren Core automatically records completed Presence turns; neither cloud agent
needs to duplicate the transcript. On a graceful stop the full session becomes a
medium-term transcript archive while the original short records remain intact.
Long-term preferences and facts retain provenance and previous revisions.

The Memory tab shows each record's `short`, `medium`, or `long` tier. Confirmed
long-term records are protected from autonomous edits or forgetting. A user can
still explicitly forget a selected record through the control center.

Artifacts created by Operator live under `%REN_DATA%\workspace` and can
be opened through the normal Windows application. `ren.sandbox.run` is available
only when Docker Desktop's engine is running. It limits CPU, RAM, PIDs and time,
mounts only the Ren workspace, makes the container filesystem read-only, and
keeps network off unless the exact task needs it. If Docker is stopped, Ren
reports the unavailable sandbox; it never silently runs the same code on Windows.

## A good first test

1. Confirm both agent cards are online and tools-ready.
   Operator's card should show at least one tool call after the research test;
   this is the reliable proof that it claimed work, not merely that its socket
   is connected.
2. Press `Win+Shift+R` and say: “Remember that I prefer short technical
   explanations.” Full autonomy saves it without a second prompt.
3. Say: “Research the official Playwright documentation using three sources
   and tell me what it is for.” Keep talking to Presence while Operator works.
4. Say: “Look at my foreground window and point to the Search button.” Ren
   should inspect it, move to a useful side, highlight it, point, then return.
5. Speak while Ren is replying to verify natural interruption.
6. Say: “Set a 10-second timer called test.” The timer must appear in Work,
   sound when due, and show a visible 30-second alert.
7. Ask Ren to remember a harmless preference. Review it in Memory, then use
   Confirm selected memory; confirm that Forget selected memory removes it.
8. Correct that preference in speech, then ask “what did I prefer before?” Ren
   should use the local history/lineage tools and distinguish the old value from
   the current one. Ask Ren to restore it only if you want to test rollback.

Memory curation uses the third XiaoZhi agent but requires no additional account,
embedding service, or local model.
Keep XiaoZhi cloud memory disabled: Ren's SQLite ledger is the authoritative copy.
The role introductions make Presence query bounded local context on meaningful
turns, Operator retrieve related context before dependent work, and Memory
extract evidence-backed facts without duplicating every transcript line.

Ren also performs deterministic evidence-preserving reflection after completed
turns. Direct requests to remember, preferred names, and clear likes/dislikes
become structured records automatically; verified Operator successes and
failures become medium-term procedures or pitfalls. Every update remains
versioned and reversible. Ren does not rewrite its executable code, role,
permissions, or safety boundaries as part of learning.

## Adult conversation preference

Open the **Experience** tab in Ren Control Center to review the local adult-mode
setting. It is enabled by default with an 18+ self-attestation and stated age 19.
Saving the control writes a Windows-user-protected local preference. Presence
can read it through `ren.preferences.status`; the setting affects conversation
only and never changes tool permissions.

## Boundaries

Ren can inspect semantic Windows controls, analyze a user-requested screen
through XiaoZhi's supplied cloud vision capability, browse, research, open
apps, click, type, highlight, and point. Both agents have every currently
implemented Ren tool and Ren does not insert approval prompts in full-autonomy
mode. The application does not expose an arbitrary command shell as an MCP
tool; actions run through Ren's implemented browser and Windows-control tools.
Operator can also read PC specifications, a Task-Manager-style performance
snapshot, and process lists. Private browser tabs require the explicit job
boundary described above even while full autonomy is active.
