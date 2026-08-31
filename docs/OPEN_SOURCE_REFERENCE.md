# Open-source reference decisions

Research snapshot: 30 August 2026. Ren adapts architecture patterns from these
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

## See-through and Anime2.5D Rig

- Semantic layer decomposition: https://github.com/shitagaki-lab/see-through
- Lightweight browser-side auto-rig reference: https://github.com/852wa/Anime2.5DRig

See-through and Anime2.5D Rig remain evaluated authoring references. Anime2.5D
Rig expects a correctly separated see-through PSD, and its own documentation
warns that neck/topwear boundaries can break and that mouth animation is simple
texture switching/deformation. That is the same failure class seen in Ren's
automatically cut portrait, so it is not used in the production runtime. The
approved face, eyes, hair, clothes, and shoulders now stay in one intact texture.

## Seam-safe connected mesh motion

- Native WPF mesh API: https://learn.microsoft.com/en-us/dotnet/api/system.windows.media.media3d.meshgeometry3d
- Native WPF 3D/2D viewport overview: https://learn.microsoft.com/en-us/dotnet/desktop/wpf/graphics-multimedia/3-d-graphics-overview
- Layered mesh-puppet reference: https://github.com/Inochi2D/inochi2d

Ren adopts Inochi2D's general principle—parameter-driven mesh deformation—but
not its layered puppet runtime, because the approved art is one flat portrait.
The production renderer maps that one texture onto WPF's built-in connected
triangle mesh. Smooth parameter fields move both irises, eyelids, and brows, while
independent spring channels bend outer hair, the ponytail, earrings, and sleeve
ornaments with different stiffness and inertia. WPF's per-frame composition
callback keeps those parameters synchronized to visible frames. Adjacent vertices
share triangles and the texture is never cut, so motion cannot open the transparent
seams produced by layered crops.

## Continuous PCM mouth deformation

- Frequency-band lip-sync reference (MIT): https://github.com/Amoner/lipsync-engine
- Full authored 2D puppet SDK evaluated: https://github.com/Inochi2D/inochi2d

Ren adopts the renderer-agnostic frequency analysis from `lipsync-engine` as a
small native C# classifier over the PCM audio already being decoded for XiaoZhi
playback. Its stable phoneme classification is converted into continuously damped
openness, width, and pucker values, so neighbouring speech shapes coarticulate
instead of snapping. The renderer also reveals restrained cavity, teeth, and tongue
shading inside the same painted lips; no alternate mouth artwork is swapped. It adds no
browser, local model, or second avatar runtime. Inochi2D remains the best
future path if Ren receives a genuinely authored layered puppet; it cannot derive
a production deformation mesh from the current flat portrait by itself.

## Scout, Prime Agent, and awesome-llm-apps

- Agno Scout: https://github.com/agno-agi/scout
- Prime Agent: https://github.com/PrimeIntellect-ai/prime-agent
- Prime Agent architecture: https://github.com/PrimeIntellect-ai/prime-agent/blob/main/packages/coding-agent/docs/architecture.md
- LLM application examples: https://github.com/Shubhamsaboo/awesome-llm-apps

Scout informed Ren's narrow context-provider contract: the cloud role asks one
bounded local provider for relevant memory and retained work instead of receiving
an unbounded transcript. Prime Agent informed restart-safe work state, append-only
events, heartbeats, evidence-backed refinements, and rollback. Ren applies those
refinement ideas only to memory salience and versioned corrections; base identity,
policy, personas, and executable tools never rewrite themselves. The cookbook's
corrective-RAG, citations, shared-memory, and MCP-routing examples remain design
references rather than an extra runtime dependency.

## Auto Company and Antigravity CLI

- Repository: https://github.com/maxmiksa/auto-company
- Antigravity CLI headless docs: https://antigravity.google/docs/cli/headless/
- Antigravity CLI repository: https://github.com/google-antigravity/antigravity-cli

Auto Company runs a 24/7 loop of expert-persona agent squads with a single
Markdown consensus file as cross-cycle memory. Ren adapts the operating model
natively instead of running the upstream bash loop in WSL: the same forced
convergence (ideate, pre-mortem GO/NO-GO, execute, no discussion-only cycles),
a consensus file under Ren's own data folder, squad personas, and circuit
breakers. Ren executes cycles through the Google Antigravity CLI in headless
print mode with the machine's cached Google sign-in, so no API keys flow
through Ren. Ren keeps its own boundaries that upstream delegates to the
engine: registered project roots only, branch-per-cycle git policy, local
commits only, verification before completion, guardrail text in every prompt,
and a full audit trail. The 14 upstream personas and 30 skills remain credited
references; Ren ships a compact squad subset.

## Deliberate exclusions

- No CAPTCHA solving, stealth fingerprinting, residential proxying, or bypass of
  site access controls.
- No unreviewed autonomous rewriting of policy, identity, or executable skills.
- No local LLM/VLM or heavy parsing model while Ren runs.
- No host command runner described as a sandbox. Docker containment is the only
  code-execution boundary, and it fails closed when unavailable.

## Microsoft OmniParser

- Repository: https://github.com/microsoft/omniparser
- Paper (vision grounding for GUI agents): https://arxiv.org/abs/2408.00203
- Models: https://huggingface.co/microsoft/OmniParser-v2.0

OmniParser converts a screenshot into structured, labeled, interactable UI
elements so a vision model can ground actions on the correct regions. It is the
strongest known reference for the pure-vision path. Ren does not run it: it
requires a local VLM, which violates Ren's no-local-models boundary, and Ren's
UIA-first control already returns named controls and stable targets without a
round-trip through a vision model. Ren keeps the door open: screenshots remain
ephemeral and are only used as cloud-agent context today, but if a future Ren
ever introduces a vision-capable cloud agent, OmniParser's YOLOv9-E interactable
detector plus icon-captioning pipeline is the approved grounding reference for
that upgrade path.

## Humanizer

- Repository: https://github.com/blader/humanizer
- Pattern source: https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing

Humanizer is an agent skill that rewrites AI-sounding prose using 35 patterns
maintained by Wikipedia's WikiProject AI Cleanup. Ren adopts the pattern list as
a review checklist for the written artifacts Ren produces (memory briefings,
research findings, job results) and as a tone guard for the Presence persona
contract, so Ren's speech avoids slop tics such as false ranges, filler,
over-agreement, and formulaic structure. Ren does not vendor the skill: Presence
is voice-first and persona-driven, and the persona contract already bans
announcing mood, over-agreeing, and sycophancy; the pattern list remains a
curation reference rather than a runtime prompt.

## Stop Slop

- Repository: https://github.com/hardikpandya/stop-slop

Stop Slop is a smaller companion skill that bans slop phrases, structural
clichés, and rhythm failures with a five-axis scoring rubric. Ren studied it
alongside Humanizer and keeps its shorter rule set as the default anti-slop
review for research and memory text. Ren does not import either skill file into
the runtime; the curated phrases list may be folded into the Memory and Research
persona contracts when a future revision refreshes those documents.

## Writer Persona

- Repository: https://github.com/cosmos-makers/writer-persona

Writer Persona extracts a writing persona from real messages, then measures how
well an AI reproduces that voice using an eight-axis stylometric rubric with a
self-similarity ceiling and information-isolated backtests. Ren adopts the
measurement ideas, not the tool: Ren's mood engine and seeded opinions are
already deterministic and locally verifiable, and the memory system's
evidence-preserving growth loop is the analogue of the backtest (records only
change on user or Research evidence, with a full supersession trail). The
self-similarity ceiling concept is recorded as the correct answer to "how
consistent should Ren sound", and the information-isolation rule mirrors Ren's
rule that Research never sees personal conversation content.
