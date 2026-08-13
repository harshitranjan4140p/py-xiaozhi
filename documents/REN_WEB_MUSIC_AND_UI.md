# Ren web, music, conversation, and UI update

## Web access

Ren now prefers Tavily for `web.search`. `web.read_page` uses Tavily advanced
extraction for public pages, including many JavaScript-rendered pages. If
Tavily is unavailable or its credits are exhausted, Ren automatically falls
back to DDGS search and the guarded local page reader.

The API key is stored in Windows Credential Manager under
`RenAI.Tavily.APIKey`; it is not stored in this repository or the JSON config.

- Run `setupTavily.bat --status` to check it.
- Run `setupTavily.bat` to replace it.
- Run `setupTavily.bat --remove` to remove it.

Tavily advanced extraction is a remote rendered-content service, not an
interactive browser. It cannot sign into accounts, click arbitrary controls,
or bypass a site's access restrictions.

## Music

The failed Audius catalogue integration and all AI-advertised music commands
have been removed. Ren will not claim it can stream a song until a legal,
reliable provider is chosen. The underlying local playback components remain
dormant for possible future use, but XiaoZhi Console cannot invoke them.

MCP heartbeat requests remain supported, so the connector does not drop when
the console sends `ping`.

## Conversation and wake phrases

Hold-to-talk and the manual/automatic mode switch were removed. The app now has
one **Start conversation / End conversation** control. A wake phrase starts the
same hands-free session. Normal follow-up speech and voice interruption work
without repeating the wake phrase, and 30 quiet seconds returns Ren to local
wake-only mode.

The additional wake phrases are: Hey, Hey there, Ok Ren, Yo Ren, Ren please,
Excuse me Ren, Hey assistant, Hello there Ren, and Are you there Ren. Bare
“Hey” uses a deliberately strict threshold because it is easy to trigger by
accident.

## Activity and permissions

Valorant, YouTube, Discord, WhatsApp, and calls no longer silence Ren. PC
activity classification is informational only.

Current file and Codex tools are intentionally read-only. Ren can inspect
allowed folders and code, but cannot edit them on the user's behalf yet. A
future write tool should use explicit allowlisted roots, block secrets and
system directories, show a preview, and require confirmation for destructive
or broad changes.

## Interface

The GUI now uses a dark cyan/violet theme and an original Ren android avatar.
The avatar has neutral, happy, excited, thinking, listening, speaking,
concerned, and alert states. Existing XiaoZhi emotion names map to these states,
and listening/speaking also drive glow and pulse animation.
