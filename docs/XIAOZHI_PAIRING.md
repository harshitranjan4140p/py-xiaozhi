# Pairing the four XiaoZhi agents

1. In the XiaoZhi console, create four agents using the persona contracts in
   `config/personas`.
2. Start Ren Core and open the Shell's Pairing panel.
3. Request a code for **Presence**. Enter that code in XiaoZhi and bind it to the
   foreground agent.
4. Request a code for **Operator**. Enter that code and bind it to the silent
   background agent.
5. Request a code for **Memory**. Enter that code and bind it to the silent
   curator agent.
6. Request a code for **Research**. Enter that code and bind it to the silent
   continuous-research agent.
7. Wait until all four cards show `paired` and then run the session test.

Never delete Ren's identity files merely to reconnect. A reset deliberately
creates a new virtual device and requires a new six-digit binding.

Operator, Memory, and Research are not given additional microphones. XiaoZhi conversational input is
Opus audio, so Ren uses Windows' lightweight built-in speech synthesizer to send
a short private machine prompt directly to the matching audio channel. That
audio is never played to the user. Operator then claims the full job identifier,
goal, constraints, and context through MCP. This keeps the UUID out of speech,
keeps Operator silent, and uses no local AI model. Memory similarly claims only
privacy-filtered inbox references through MCP and cannot use desktop tools.
Research claims one local mission at a time, receives only a privacy-filtered
interest packet from Memory, uses public read-only research tools, and writes cited
findings plus provisional Ren positions to the local ledger. Completion triggers
the next mission after a short technical handoff.

After pairing, press **Connect** on all four cards. A queued job automatically wakes
when Operator connects, pending curation wakes when Memory connects, and due
continuous interest-guided work wakes when Research connects. If any identity is reset, that role will require a
new code; the other role is unaffected.
