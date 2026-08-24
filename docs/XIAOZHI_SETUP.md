# XiaoZhi console setup for Ren

Ren uses two separate XiaoZhi agents and two separate virtual devices. Do not
bind both device codes to the same agent.

## Presence agent

- Agent name / assistant nickname: `Ren`
- Dialogue language: `English`
- Voice: choose the English voice you want to hear every day
- Role introduction: paste the complete contents of
  `config/personas/presence.md`
- Memory type: `No memory`, `Disabled`, or the equivalent option
- Current memory: clear it before first use
- Language model: start with the free XiaoZhi Lite/free model; it must support
  device MCP/function tools
- Advanced settings: keep defaults initially
- MCP settings: leave external MCP server fields empty. Ren supplies its tools
  through the paired device connection; do not enter a localhost URL.
- After a Ren update, use the Control Center's `Copy role introduction` button,
  replace the complete Presence role text in the console, save, and reconnect.

## Operator agent

- Agent name / assistant nickname: `Ren Operator`
- Dialogue language: `English`
- Voice: any default voice; Ren does not play Operator audio
- Role introduction: paste the complete contents of
  `config/personas/operator.md`
- Memory type: `No memory`, `Disabled`, or the equivalent option
- Current memory: clear it
- Language model: use a free model that supports MCP/function tools
- Advanced settings: keep defaults initially
- MCP settings: leave external MCP server fields empty
- After a Ren update, replace the complete Operator role text from the Control
  Center, save, and reconnect so new tools are understood. The current release
  requires `ren.jobs.claim`; an older Operator prompt cannot accept background
  work and Ren will report that setup error after three safe retries.

## Why XiaoZhi memory should be off

Ren already has one local, reviewable memory database. Keeping XiaoZhi memory
enabled would create three competing memories: Presence cloud memory, Operator
cloud memory, and Ren local memory. Operator could also retain private job or
screen details. Disable and clear cloud memory for both agents. The live
conversation still has its normal current-session context, while durable facts
are stored through Ren's memory tools.

## Pair and connect

1. Save both role configurations. XiaoZhi notes that configuration changes may
   require the device to reconnect before they take effect.
2. In Ren Control Center, copy each role prompt if needed.
3. Request the Presence six-digit code and add/bind that device to the Ren
   Presence agent.
4. Request the Operator code and bind it to Ren Operator.
5. Ren automatically connects paired agents and retries dropped connections.
6. Both cards must say `[ONLINE] Connected to XiaoZhi`.

For this release, repaste and save **both** role introductions even if the two
devices were already paired. Pairing proves device identity; it does not update
the cloud agent's Role Introduction. Disconnect and reconnect each card after
saving so XiaoZhi refreshes its MCP tool session.

If a card says `[RECONNECTING]`, read the error shown beneath it. `Disconnect`
turns off automatic reconnection for that role; `Connect` enables it again.
