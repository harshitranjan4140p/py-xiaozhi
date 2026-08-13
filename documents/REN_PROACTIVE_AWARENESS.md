# Ren proactive awareness

Ren starts these features automatically when `runAI.bat` is opened.

## Wake words

The active wake identity is **Ren**, not Jarvis. Supported phrases are:

- Ren
- Hey Ren
- Hi Ren
- Hello Ren
- Wren, Ran, Run, Rain, and Rin
- Hey Wren, Hey Ran, Hey Run, and Okay Ren
- Hey, Hey there, Ok Ren, Yo Ren, Ren please, Excuse me Ren, Hey assistant,
  Hello there Ren, and Are you there Ren

The short one-word variants use stricter thresholds to reduce accidental wakes.

## PC activity awareness (informational only)

Ren can read Windows application metadata without taking screenshots.

- Ren can report the foreground process, active window, game/media category,
  and whether a supported call app is using the microphone.
- This information never silences Ren. Valorant, YouTube, Discord, WhatsApp,
  and calls no longer block wake words, conversation, or proactive alerts.
- One wake phrase opens a hands-free conversation. You can continue talking and
  interrupt naturally without repeating it. After 30 quiet seconds, microphone
  streaming stops and the local wake detector waits for the next wake phrase.

Ask “Ren, what am I doing on my PC?” to let the cloud assistant call the local `self.system.activity_context` tool.

## Proactive Gmail

Both configured Gmail accounts are checked read-only over IMAP TLS every 60 seconds.

- The first run records the current newest message, so old inbox mail is not announced.
- High-priority mail is identified locally using Gmail's importance marker and deterministic rules for urgency, required action, security alerts, payment problems, deadlines, meeting changes, school, and career timing.
- Newsletters, promotions, social notifications, and bulk mail remain silent.
- High-priority mail produces an English Windows voice alert with sender, subject, and a short summary.
- One-time passwords, verification codes, security codes, PINs, and URLs are redacted from spoken summaries.
- Classification and proactive summaries stay on this PC. Email is sent to the XiaoZhi cloud only if you later ask the conversational assistant to search or read it through a Gmail tool.
- No mail is sent, deleted, archived, downloaded, or marked as read.

## Performance and GPU

The always-on Sherpa wake model now uses one CPU worker and waits for microphone frames instead of polling 200 times per second. On the current PC, measured whole-machine CPU use fell from roughly 32–35% to about 3.8% while idle.

The installed Sherpa Windows wheel is CPU-only. NVIDIA GPU support would require a CUDA-enabled Sherpa package plus a compatible CUDA/cuDNN runtime. The GTX 1080 is better reserved for future local speech recognition or an LLM, where GPU acceleration has a meaningful payoff.

## Configuration

Advanced options are in the user configuration under `PROACTIVE_OPTIONS`:

```json
{
  "ENABLED": true,
  "GMAIL_ENABLED": true,
  "GMAIL_POLL_SECONDS": 60,
  "SPEAK_HIGH_PRIORITY": true
}
```

The Gmail poll interval is clamped between 30 seconds and 15 minutes. Restart Ren after manually changing these options.

## Quick test

1. Say “Hey Ren”, wait for listening, and ask one question.
2. Reply normally after the answer without repeating Ren. Interrupt Ren while it
   speaks and confirm it handles the new sentence.
3. Wait at least 30 quiet seconds, then speak without a wake phrase and confirm
   no new conversation opens.
4. Focus YouTube, Valorant, or Discord and say a wake phrase. Conversation must
   still start normally; there is no activity quiet mode.
5. Ask “What am I doing on my PC?” and confirm activity is reported without
   muting the assistant.
6. Send one account an email with “Urgent: action required today” in the subject.
   Ren should announce it within about one minute when it is not already speaking.
