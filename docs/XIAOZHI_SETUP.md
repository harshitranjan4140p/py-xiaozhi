# XiaoZhi console setup for Ren

Ren uses four separate XiaoZhi agents and four separate virtual devices. Do
not bind more than one device code to the same agent.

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

## Memory agent

- Agent name / assistant nickname: `Ren Memory`
- Dialogue language: `English`
- Voice: any default voice; Ren does not play Memory audio
- Role introduction: paste the complete contents of
  `config/personas/memory.md`
- Memory type: `No memory`, `Disabled`, or the equivalent option
- Current memory: clear it
- Language model: use a model that reliably supports MCP/function tools
- MCP settings: leave external MCP server fields empty
- Purpose: silently curate privacy-filtered completed conversations and verified
  Operator outcomes. This role has no Windows, browser, screen, clipboard, job,
  avatar, or speaking tools.

## Research agent

- Agent name / assistant nickname: `Ren Research`
- Dialogue language: `English`
- Voice: any default voice; Ren does not play Research audio
- Role introduction: paste the complete contents of
  `config/personas/research.md`
- Memory type: `No memory`, `Disabled`, or the equivalent option
- Current memory: clear it
- Language model: use a model that reliably supports MCP/function tools and
  public web research
- MCP settings: leave external MCP server fields empty
- Purpose: silently run continuous back-to-back Memory-guided research missions
  and write cited, confidence-scored findings with provisional Ren positions. This role cannot install tools, invoke
  Codex, edit code, read personal memory, control Windows, or send messages.

## Why XiaoZhi memory should be off

Ren already has one local, reviewable memory database. Keeping XiaoZhi memory
enabled would create five competing memories: Presence cloud memory, Operator
cloud memory, Memory cloud memory, Research cloud memory, and Ren local memory. A cloud role could also retain private job or
screen details. Disable and clear cloud memory for all four agents. The live
conversation still has its normal current-session context, while durable facts
are stored through Ren's memory tools.

## Pair and connect

1. Save all four role configurations. XiaoZhi notes that configuration changes may
   require the device to reconnect before they take effect.
2. In Ren Control Center, copy each role prompt if needed.
3. Request the Presence six-digit code and add/bind that device to the Ren
   Presence agent.
4. Request the Operator code and bind it to Ren Operator.
5. Request the Memory code and bind it to Ren Memory.
6. Request the Research code and bind it to Ren Research.
7. Ren automatically connects paired agents and retries dropped connections.
8. Presence must show `[ONLINE]`; Operator, Memory, and Research must show `[READY]`.

For this release, repaste and save **all four** role introductions even if the
devices were already paired. Pairing proves device identity; it does not update
the cloud agent's Role Introduction. Disconnect and reconnect each card after
saving so XiaoZhi refreshes its MCP tool session.

If a card says `[RECONNECTING]`, read the error shown beneath it. `Disconnect`
turns off automatic reconnection for that role; `Connect` enables it again.
