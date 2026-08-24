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
companion to open the control center, request one code for
Presence and another for Operator, enter each code into its own XiaoZhi console
agent, then connect both cards. Press `Win+Shift+R` to talk or interrupt; drag
the character to move it and double-click it to open controls.

The packaged avatar keeps the lightweight half-body large-ponytail rig as its
normal bottom-right rest form. During movement, pointing, and active jobs it
reveals Ren's new transparent full-body Indo-futurist action form, then returns
to the position the user saved. The rest rig retains randomized blinking,
breathing/sway, independent pointer-following eyes, spring-driven hair layers,
audio-driven mouth states, and pointing poses. The avatar is visible in normal
screen recordings while transient annotation and control windows stay
capture-excluded.
It runs inside Ren Shell, with no separate VTuber application or 3D process.
Local timers persist across restarts and alert through the avatar and Presence.
Completed Operator jobs are relayed back to Presence and remain visible in the
Work tab with their result data.

Ren automatically archives completed Presence exchanges locally. Short memory
tracks the active session, medium memory retains episodes and immutable session
transcripts, and long memory retains confirmed durable facts with provenance and
revision history. XiaoZhi cloud memory should remain disabled for both agents.
