# Ren voice and context plan

## Product contract

Ren remains continuously available while the microphone bridge is enabled, and
ordinary spoken turns do not require a wake word. Ren must never narrate silence,
threaten to leave, or treat silence as a conversational turn.
Explicit timers, completed jobs, and high-value configured alerts may initiate a
short proactive turn. The user can mute or disable those sources independently.

## Implemented baseline (continuous-listening revision)

- Accept every completed spoken Presence turn without an opening wake address.
- Keep continuous listening active after each answer while treating silence as
  no event and producing no silence narration.
- Retain the local wake gate only as an explicit opt-in compatibility mode.
- Tell Presence to understand Indian English, Hindi, and Hinglish, preserve
  Indian names, and mirror the user's language mix.
- Expose rejected-transcript counts in Presence diagnostics.

## Phase 2: optional local wake detection — implemented but disabled by default

When explicitly enabled, the on-device keyword spotter runs before cloud upload:

1. Run a small streaming keyword model over the existing 16 kHz mono PCM.
2. Keep a bounded two-second RAM-only pre-roll so “Ren, do this” is not clipped.
3. Upload nothing until the local detector fires; then send pre-roll and live
   audio until end-of-speech.
4. Calibrate against the user's own recordings of `Ren` in Indian English,
   Hindi, and common room noise; report false accepts/rejects in diagnostics.
5. Keep push-to-talk as a deterministic fallback.

The implementation uses the vendored 3.3M English sherpa-onnx keyword model and
an isolated worker process. It is not launched in the default continuous-listening
configuration. `Win+Shift+R` remains the talk/interrupt toggle.

## Phase 3: multilingual transcription quality — implemented framework

Wake detection and full speech recognition remain separate problems. XiaoZhi is
the declared full-speech provider; Ren now adds:

- a user-editable phrase list for names, places, apps, and recurring Hindi words;
- contextual rescoring from confirmed local profile facts, never raw secrets;
- a correction loop that records only explicit corrections;
- a repeatable audio corpus and word-error-rate suite covering Indian English,
  Hindi, Hinglish, soft speech, distance, fan noise, and speaker echo;
- visible confidence and a one-word clarification only when uncertainty changes
  an action.

Ren does not claim universal language coverage. Every turn exposes its declared
provider, detected/reported language, confidence when supplied, normalization,
and latency. `/api/v1/speech/evaluate` measures a supplied multilingual corpus.

## Phase 4: useful proactive awareness — implemented

The always-on RAM-only foreground app/window/focus ring now produces redacted,
scored situation candidates for persistent errors, stalled downloads, and long
focus sessions. It also joins every substantive spoken turn through the automatic
context packet. It does not infer permission from onscreen content.

1. Convert stable activity patterns into ephemeral candidates such as a long
   build, repeated error dialog, stalled download, or focused work session.
2. Score usefulness, urgency, confidence, interruption cost, and cooldown.
3. Speak only above a high threshold; otherwise surface a silent visual hint.
4. Never proactively expose messages, credentials, private browsing, or sensitive
   app titles. Suppress speech during calls, presentations, media playback, and
   quiet hours unless a user-configured critical rule applies.
5. Give every proactive observation a source, reason, and one-click disable path.

## Phase 5: “get to know me” structure — implemented

The local profile API and Presence tools use these explicit, versioned schemas:

- **Profile:** preferred name/pronunciation, languages, timezone, accessibility.
- **Vocabulary:** people, projects, apps, places, and pronunciation aliases.
- **Preferences:** response length, initiative level, interruption tolerance.
- **Projects:** goals, current state, decisions, blockers, next actions.
- **Routines:** confirmed recurring patterns, with evidence and expiry.
- **Boundaries:** topics/apps never observed, stored, or mentioned proactively.

Profile facts require explicit confirmation and keep correction/removal history.
Vocabulary aliases normalize future transcripts. Raw audio, transcripts in the
metrics ledger, screenshots, credentials, and incidental background conversation
never become profile memory.

## Acceptance checks

Automated behavior and contracts are covered by the Python and .NET suites.
The following acoustic checks require the user's actual microphone, rooms, and
voice corpus before real-world accuracy can be claimed:

- Ten minutes of silence produces zero audible output.
- Ordinary Indian English, Hindi, and Hinglish turns are accepted without a wake
  word and preserve the full request.
- Speaker playback does not self-trigger.
- Proactive speech is rare, attributable, configurable, and suppressed in
  sensitive contexts.
- A dashboard shows wake accepts, false rejects, ignored turns, ASR confidence,
  language route, and response latency without retaining raw audio.
