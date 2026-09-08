# Ren speech-to-text migration plan

Status: research and evaluation plan only. The active XiaoZhi speech-to-text path is unchanged.

## Goal

Replace the current recognizer only after a candidate proves that it can handle Indian English, Hindi, and natural Hinglish code-switching without making Ren feel slower. The recognizer must preserve partial results, endpointing, interruption, and the existing normalized transcript/metrics interface.

## Recommended architecture

Use a provider-neutral streaming adapter between `AudioBridge` and Presence:

1. A local VAD owns speech start/end and barge-in timing.
2. A streaming recognizer emits unstable partial text for responsiveness.
3. A final-pass recognizer corrects the utterance using a small, user-approved vocabulary of names, projects, and Indian terms.
4. The existing profile normalizer handles only proven recurring substitutions; it must not rewrite ordinary Hindi or English.
5. Every candidate writes the same latency, language, confidence, correction, and rejection metrics to `speech_metrics`.

This two-pass shape keeps the first response fast while allowing a stronger multilingual model to repair code-switches. Sherpa-ONNX already documents two-pass streaming plus non-streaming recognition, and Ren already carries its runtime dependency. OpenAI's current catalog also exposes dedicated low-latency live transcription and higher-accuracy transcription models, so a cloud adapter can be evaluated behind the same interface without committing the product to one provider.

## Candidates to benchmark

- Cloud: OpenAI live transcription for the streaming pass, with a higher-accuracy transcription model as the optional final pass.
- Local GPU: faster-whisper with a multilingual Whisper checkpoint, VAD, and bounded hotwords/initial context.
- Local CPU/offline: sherpa-onnx streaming recognition plus a multilingual Whisper final pass.
- Current XiaoZhi recognizer: keep as the baseline and rollback option.

Do not select a winner from generic English benchmarks. Whisper is multilingual, but its own model card warns that performance varies by language, accent, noise, and demographic conditions. Ren needs a user-specific evaluation.

## Hinglish test corpus

Record 150-250 short, consented clips in the actual room and microphone setup:

- Indian English commands and dictation.
- Hindi in Devanagari.
- Romanized Hindi.
- Sentence-level and within-sentence Hinglish code-switching.
- Names, local places, app names, project vocabulary, numbers, dates, currency, and timer phrases.
- Quiet room, fan/AC, music, distant speech, and interrupted speech.
- Short acknowledgements and long natural requests.

Keep transcripts local. Split speakers/recording sessions between tuning and evaluation so vocabulary tuning cannot overfit the final score.

## Acceptance gates

- Final mixed-language word error rate improves by at least 25% relative to the current baseline.
- Named-entity error rate is below 8% after approved vocabulary hints.
- Median first-partial latency is at most 250 ms; p95 at most 500 ms.
- Median finalization after end-of-speech is at most 450 ms; p95 at most 900 ms.
- False end-of-turn and false wake rates do not regress.
- A 30-minute continuous soak has no dropped turns, growing memory, or stuck listening state.
- Offline failure falls back cleanly to the current provider and never converts silence into a user request.

## Rollout

1. Add the adapter and replay harness without changing the active provider.
2. Capture baseline metrics with the current recognizer.
3. Run all candidates against the frozen corpus and publish a per-language/error-category report.
4. Shadow the winner locally: transcribe but do not send its text to Presence.
5. Canary it behind a config flag for 10% of turns, then 50%, then 100%.
6. Keep one-click rollback and the existing `xiaozhi-cloud-auto` path for at least two stable releases.

## Primary references

- [OpenAI model catalog](https://developers.openai.com/api/docs/models)
- [OpenAI Whisper model card](https://github.com/openai/whisper/blob/main/model-card.md)
- [faster-whisper project](https://github.com/SYSTRAN/faster-whisper)
- [sherpa-onnx two-pass microphone example](https://github.com/k2-fsa/sherpa-onnx/blob/master/python-api-examples/two-pass-speech-recognition-from-microphone.py)
