# Ren AI: XiaoZhi external MCP endpoint

This connection lets the XiaoZhi cloud agent discover and call Ren's tools on
this PC while Ren AI is running. The MCP endpoint is a credential: anyone who
has it may be able to connect tools to the associated XiaoZhi agent.

## Set up

1. Double-click `setupMCP.bat`.
2. Paste the complete endpoint copied from the XiaoZhi Console. The prompt is
   intentionally hidden.
3. Restart Ren with `runAI.bat`.
4. In the XiaoZhi Console, refresh the MCP endpoint status. It should show the
   Ren AI server and its tool list.

The endpoint is stored in Windows Credential Manager under
`RenAI.XiaoZhi.ExternalMCP`. It is never written to the repository, Ren's JSON
configuration, or ordinary logs.

Use `setupMCP.bat --status` to check whether a credential exists. Use
`setupMCP.bat --remove` to disconnect and return to the MCP channel carried by
the normal voice connection. Restart Ren after either change.

## What it provides

Depending on the switches in Ren Settings > MCP tools, the agent can use:

- current date/time, timers, countdowns, weather, web search, and page reading;
- read-only PC information, process/app inspection, and permitted file access;
- read-only Gmail account status, search, and message summaries;
- read-only Google Calendar event listing and search after private iCal setup;
- volume and application controls;
- no online music catalogue (the unreliable Audius integration was removed);
- bounded, read-only Codex CLI project inspection;
- camera and screenshot tools; and
- extra Ren MCP plugins installed later.

MCP is a tool interface, not extra intelligence or memory by itself. It gives
the model named, structured actions and sends each action's result back to the
conversation. Ren must remain running and online for PC-local tools to work.

## Safety

Disable tools you do not want exposed in Ren Settings > MCP tools. Treat screen,
camera, Gmail, files, and application-control tools as sensitive. The XiaoZhi
cloud still chooses and relays tool calls, and tool results needed for an answer
are returned to that cloud conversation.
