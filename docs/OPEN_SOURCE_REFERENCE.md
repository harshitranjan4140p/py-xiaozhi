# Open-source reference decisions

Research snapshot: 24 August 2026. Ren adapts architecture patterns from these
projects; it does not vendor their complete runtimes or character assets.

## Hermes Agent

- Repository: https://github.com/NousResearch/hermes-agent
- Browser contract: https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/browser.md
- Sessions and FTS5: https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/sessions.md
- Persistent memory: https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/memory.md
- Tool registry: https://github.com/NousResearch/hermes-agent/blob/main/website/docs/reference/tools-reference.md
- Security boundary: https://github.com/NousResearch/hermes-agent/blob/main/SECURITY.md

Ren adopts the isolated browser transaction, durable sessions, discoverable tool
catalog, and real-sandbox principle. It does not import Hermes's entire tool
surface because that would duplicate Ren's two-agent orchestration, add many
unused credentials/dependencies, and make tool choice less reliable.

## Microsoft UFO

- Repository: https://github.com/microsoft/UFO
- Architecture: https://github.com/microsoft/UFO/blob/main/documents/docs/ufo2/overview.md
- Application agent: https://github.com/microsoft/UFO/blob/main/documents/docs/ufo2/app_agent/overview.md
- State machine: https://github.com/microsoft/UFO/blob/main/documents/docs/ufo2/app_agent/state.md
- Session persistence: https://github.com/microsoft/UFO/blob/main/documents/docs/server/session_manager.md

Ren adopts durable job states, a shared execution ledger, and UIA/DOM-first
control. It keeps raw pointer coordinates as a verified fallback and preserves a
hard ownership boundary around personal browser tabs.

## AIRI

- Repository and avatar roadmap: https://github.com/moeru-ai/airi#current-progress--roadmap

Ren adopts the behavioral idea of idle attention, blinking, look-at, and avatar
states. It uses its own original character art and lightweight WPF renderer; it
does not import AIRI's Electron/WebGPU/game stack or assume third-party character
assets inherit the repository license.

## Deliberate exclusions

- No CAPTCHA solving, stealth fingerprinting, residential proxying, or bypass of
  site access controls.
- No unreviewed autonomous rewriting of policy, identity, or executable skills.
- No local LLM/VLM or heavy parsing model while Ren runs.
- No host command runner described as a sandbox. Docker containment is the only
  code-execution boundary, and it fails closed when unavailable.
