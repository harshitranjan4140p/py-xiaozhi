# Ren voice reliability validation

Date: 2026-09-05. Scope: existing working tree, with earlier local changes preserved.

The user's main usability problem was voice or conversation stopping. Ren's
intended workflow is an always-present Windows voice companion: Presence handles
conversation, Operator executes durable work, Memory curates local knowledge,
and Research maintains its separate mission chain. The WPF Shell owns audio,
avatar and desktop execution; Python Core owns cloud sessions and durable state.

## Changes in this pass

- Local startup no longer waits for paired cloud agents to connect. Startup
  attempts are tracked, cancelled on shutdown, and retried after network failure.
- Cloud connection changes are serialized per role. Disconnect cancels pending
  startup, pairing and reconnect tasks. A retry cannot reconnect after an explicit
  disconnect; a connection finishing during shutdown is closed. Reconnect refreshes
  cloud configuration, and revoked pairing stops automatic retries.
- Speech recovery runs independently of microphone frames. A missing TTS stop
  after ten seconds without audio uses the normal stop/resume transition, including
  manual notification and wake authorization state. Short network gaps are tolerated.
- Long tool calls no longer block the cloud receive loop from reading audio,
  speech events or connection closure. Up to 16 calls are tracked and executed in
  order; remaining work is cancelled and drained when the session ends.
- Microphone health checks detect devices that never produce their first frame.
  Resuming capture after playback gets a new grace period.
- The Shell retries listening even if the local audio socket remains open after a
  failed listening request, using the existing voice lifecycle lock.
- Cloud initialization instructions now match continuous listening by default;
  the old unconditional requirement to address Ren was removed. Configured
  wake-word mode still receives its explicit gate instruction.
- Shell event sends have a five-second deadline including lock contention, so a
  stalled client cannot indefinitely block broadcasts or runtime shutdown.
- Local audio WebSocket handlers recognize disconnect messages and drain both
  forwarding tasks before releasing the subscription.
- The Operator persona was shortened below the repository's validation limit.

## Executed validation

- Initial normal-account baseline after the persona correction: 211 Python tests,
  14 .NET tests, clean Release build and passing avatar validation.
- Full suite after the main fixes: 218 Python tests, 14 .NET tests, zero build
  warnings/errors and passing avatar validation.
- Final focused XiaoZhi suite after the pairing guards and wake-instruction fix:
  33 tests passed, including two additional wake-mode cases. This gives 220 distinct
  passing Python tests across the full and final focused runs; the entire suite
  was not repeated after those final changes.
- Regressions cover offline/nonblocking startup, cancellation on shutdown and
  disconnect, serialized connection requests, failed-start retry, missing-TTS-stop
  recovery without microphone frames, normal speech gaps, audio delivery during
  slow tool work, and stalled local event clients.
- `git diff --check` passed.
- Published the updated Shell into `artifacts/app`, then launched through the
  normal launcher under the user's Windows account.
- Live check: all four roles connected with tools initialized; Presence listening
  and forwarding microphone frames. The initial sample forwarded 198/198 frames
  with zero drops. No transcript contents or credentials were copied into this report.
- The user confirmed that two spoken turns and Win+Shift+R interruption worked.
- After the final instruction fix, Core archived and quiesced in 0.55 seconds with
  no errors, then the Shell automatically restarted it. Health returned active,
  with one Shell executor, all four roles connected, and Presence listening again.
  During reconnect, some incoming microphone frames arrived before cloud readiness;
  counters are not a measure of acoustic or semantic quality.

## Practical limits

Windows DPAPI tests cannot run successfully under this session's restricted
sandbox identity; they passed under the normal Windows account. No Windows
security policy was changed. Existing pairing and memory were retained; the
normal runtime initialization and archive lifecycle updated its own durable data.

This validates the repaired voice paths, not every possible assistant task.
Gmail/WhatsApp sending, external autonomous task correctness, arbitrary custom
skills, research quality, long-duration voice soak testing, and physical device
unplug/replug behavior were not end-to-end certified. Cloud availability, speech
recognition and model behavior remain external dependencies. Earlier local code
changes were not committed or replaced as part of this pass.

Ren was left running. Use `start.bat` for later launches and Win+Shift+R to talk
or interrupt. The control center remains available from the tray menu.
