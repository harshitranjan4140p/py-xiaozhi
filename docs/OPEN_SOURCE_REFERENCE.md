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

## Deliberate exclusions

- No CAPTCHA solving, stealth fingerprinting, residential proxying, or bypass of
  site access controls.
- No unreviewed autonomous rewriting of policy, identity, or executable skills.
- No local LLM/VLM or heavy parsing model while Ren runs.
- No host command runner described as a sandbox. Docker containment is the only
  code-execution boundary, and it fails closed when unavailable.
