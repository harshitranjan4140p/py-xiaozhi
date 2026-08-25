# Ren

Ren is a Windows-first embodied AI companion inspired by the experience of a
constant, capable workshop companion. It uses two separately paired XiaoZhi
cloud agents:

- **Presence** owns voice, personality, conversation, and visible guidance.
- **Operator** runs silent autonomous background jobs and tool calls.

Google ADK coordinates work without becoming a third conversational model.
Ren deliberately runs no local LLM, VLM, ASR, or neural TTS model. Windows'
built-in speech engine is used only to carry short private prompts to the silent
Operator; that audio is not played to the user.

## Current architecture

- `src/Ren.Shell` — Windows controller, overlay, UI Automation, voice bridge,
  and autonomous Windows actions.
- `services/ren-core` — local API, dual XiaoZhi bridge, ADK workflow director,
  durable jobs, three-tier session memory, permissions, free web research, an
  India-aware isolated visible browser, managed artifacts, a fail-closed Docker
  sandbox, and shell event routing.
- `config` — autonomy configuration and agent persona contracts.
- `docs` — architecture, security, pairing, and operating documentation.
- `external/py-xiaozhi` — upstream compatibility reference; not modified by Ren.

## Active autonomy mode

- Screenshots are ephemeral unless the user explicitly saves one.
- `full_control = true` gives both Presence and Operator every implemented Ren
  tool.
- Browser control, app opening, clicking, and typing execute immediately with
  no interactive Ren approval prompt.
- Existing personal browser tabs remain isolated unless the user explicitly
  asks Ren to operate the current tab; normal web work uses Ren's own profile.
- Ren records tool activity in its local audit database and remains bound by
  the permissions of the signed-in Windows account.

## Development entry points

See [docs/EVIE_SETUP.md](docs/EVIE_SETUP.md),
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md), and
[docs/XIAOZHI_SETUP.md](docs/XIAOZHI_SETUP.md). The researched Hermes, UFO, and
AIRI design decisions are recorded in
[docs/OPEN_SOURCE_REFERENCE.md](docs/OPEN_SOURCE_REFERENCE.md).

## Run it

The normal way to start Ren is to double-click `start.bat` in the project
folder. It safely handles Windows PowerShell policy and will not open a second
copy when Ren is already running.

For first-time setup from PowerShell, run
`powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\setup.ps1` once,
then use the same form with `scripts\start-ren.ps1` to launch. Click the
Ren tray icon's right-click menu to open the control center, request one code for
Presence and another for Operator, enter each code into its own XiaoZhi console
agent, then connect both cards. Press `Win+Shift+R` to talk or interrupt. Press
`F10` (or `Fn+F10` when your keyboard uses media-key mode) to hide/show Ren.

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
It runs inside Ren Shell, with no separate VTuber application or 3D process.
Local timers persist across restarts and alert through the avatar and Presence.
Completed Operator jobs are relayed back to Presence and remain visible in the
Work tab with their result data.

Ren automatically archives completed Presence exchanges locally. Short memory
tracks the active session, medium memory retains episodes and immutable session
transcripts, and long memory retains confirmed durable facts. Retrieval builds a
bounded packet across profile, knowledge, episode, procedure, and commitment
views, plus relevant durable jobs. Stable fact slots preserve contradictions as
supersession lineage; feedback, revision history, and explicit rollback keep
corrections inspectable and reversible. No local model is used. XiaoZhi cloud
memory should remain disabled for both agents.

An evidence-preserving growth loop learns direct statements such as “remember
that”, “call me”, and clear preferences, plus verified successes and failures
from Operator jobs. Repeated evidence reinforces one stable record; changes keep
their supersession history. It never self-modifies executable code or policy.

The Control Center's **Experience** tab contains a local adult-conversation
preference. It defaults to enabled for the user's self-attested age of 19 and is
protected for the current Windows account. It changes conversational tone only
where the connected XiaoZhi model allows it; it does not grant new browser,
filesystem, system, or network permissions. No local model is installed or
downloaded by Ren. A future OpenAI-compatible local endpoint can be integrated
separately.
