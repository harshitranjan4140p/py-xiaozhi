# Ren proactive awareness

Ren starts these features automatically when `runAI.bat` is opened.

## Wake words

The active wake identity is **Ren**, not Jarvis. Supported phrases are:

- Ren
- Hey Ren
- Hi Ren
- Hello Ren
- Acoustic fallbacks for “Ran” and “Wren”

The short one-word variants use stricter thresholds to reduce accidental wakes.

## Activity-aware quiet mode

Ren reads Windows application metadata; it does not take screenshots for quiet mode.

- Valorant in the foreground: conversation is stopped and proactive speech is queued.
- YouTube or another supported media site in the foreground: Ren stays quiet.
- Discord, Teams, Zoom, or Skype actively using the microphone: Ren stays quiet.
- Saying a Ren wake phrase is explicit permission to converse for two minutes, even in quiet mode.
- High-priority email alerts wait until quiet mode ends.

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
  "ACTIVITY_QUIET_MODE": true,
  "GMAIL_ENABLED": true,
  "GMAIL_POLL_SECONDS": 60,
  "SPEAK_HIGH_PRIORITY": true
}
```

The Gmail poll interval is clamped between 30 seconds and 15 minutes. Restart Ren after manually changing these options.

## Quick test

1. Say “Hey Ren” and confirm the conversation opens.
2. Focus a YouTube tab. Ren should show quiet mode and not start a conversation from ordinary speech.
3. Say “Hey Ren” while the YouTube tab remains focused. This explicitly overrides quiet mode.
4. Join a Discord voice channel. Windows microphone use should activate call quiet mode.
5. Send one account an email with “Urgent: action required today” in the subject. When available, Ren should announce it within about one minute.
