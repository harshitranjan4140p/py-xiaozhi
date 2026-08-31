# Ren Memory Agent: research, diagnosis, and implemented design

Research snapshot: 2026-08-25

## Executive decision

Ren should use a third XiaoZhi agent, but it should **not** be a third conversational personality and it should **not** own a second memory database. It is a silent background **Memory Curator**. Presence, Operator, and Memory coordinate through Ren Core's durable local SQLite blackboard. The local database is the authority; the generated Markdown briefing is only an always-ready human-readable view.

The main failure was not the absence of storage. Ren already had durable short/medium/long tiers, FTS5 recall, session transcripts, revisions, supersession, feedback, and conservative consolidation. The actual gaps were:

1. Recall depended on a cloud model choosing to call a tool. A capable model can still forget.
2. Deterministic extraction recognized only a narrow set of explicit phrases.
3. Presence exchanges and Operator outcomes did not enter one durable semantic-curation queue.
4. Maintenance could deduplicate/promote, but could not understand decisions, changing project state, relationships, or reusable lessons.
5. There was no always-ready briefing that a person could inspect.
6. Direct agent-to-agent chat would create duplicated turns, races, and self-reinforcing false memories.

The implementation therefore adds guaranteed local capture plus at-least-once background curation. It does not pretend that XiaoZhi's remote LLM can be invisibly wrapped before inference: MCP exposes tools after the remote model chooses to use them. Presence is consequently instructed to query local context at the start of every meaningful turn. A future local or controllable model gateway can replace that instruction with automatic pre-inference context injection.

## What other memory systems teach us

| System | Useful design | Risk or mismatch | Ren decision |
|---|---|---|---|
| [NVIDIA NeMo Agent Toolkit memory](https://docs.nvidia.com/nemo/agent-toolkit/1.5/build-workflows/memory.html) | Its automatic wrapper guarantees capture and retrieval because LLMs can forget memory tool calls; backends are pluggable. | Ren cannot wrap XiaoZhi's cloud inference request from the local MCP side. | Guarantee capture locally now; require Presence recall by contract; plan a true wrapper only when Ren controls the model call. |
| [NVIDIA nooa-memory](https://github.com/NVIDIA-NeMo/labs-OO-Agents/blob/main/packages/nooa-memory/src/nooa_memory/README.md) | Local SQLite, deterministic embeddings, explicit remember/recall/reflect/forget, additive opt-in. | A second store would split authority and complicate migration. | Keep Ren's richer SQLite store; adopt the small local, inspectable, additive philosophy. |
| [Google ADK MemoryService](https://adk.dev/sessions/memory/) | Separates session state from searchable long-term knowledge; supports full-session, event-delta, and explicit-memory ingestion. Multiple runners share one service. | InMemoryMemoryService is non-durable; managed Memory Bank/RAG require Google Cloud. | Keep ADK for orchestration but use Ren SQLite as the shared service. The inbox resembles event-delta ingestion. |
| [Mem0 architecture](https://github.com/mem0ai/mem0/blob/main/docs/core-concepts/how-it-works.mdx) | Clear extraction and retrieval phases; context lookup, fact extraction, deduplication, entity/temporal signals, and user/agent/run scoping. | Adding Mem0 would introduce another database/vector layer and migration surface; OSS quality depends on configured stores. | Adopt two-phase flow, stable scopes/keys, and source-grounded extraction without replacing Ren storage. |
| [LangMem](https://github.com/langchain-ai/langmem) | Combines hot-path memory tools with a background manager that extracts, consolidates, and updates knowledge without delaying chat. | Its examples warn that InMemoryStore is lost on restart; model/API dependencies would be new runtime requirements. | The third XiaoZhi agent becomes Ren's background manager; explicit tools remain available in the hot path. |
| [Letta memory-first design](https://github.com/letta-ai/letta-code/blob/main/src/agent/prompts/letta.md) | Bounded always-in-context blocks, immutable recall history, external files, lean indexes, and explicit warnings not to store secrets. Git-backed memory makes evolution inspectable. | Git-tracking private conversational memory is unnecessary for Ren and may increase exposure. | Generate one lean briefing while keeping version history in SQLite, not Git. |
| [Graphiti](https://github.com/getzep/graphiti) | Bi-temporal facts and group-scoped sequential ingestion handle facts that change over time and reduce races. | A graph database is operationally heavy for a single-user desktop assistant; ingesting every turn as graph truth creates noise. | Use stable `(subject, memory_key)` slots, supersession links, source time, and one serial curator. Revisit a graph only when multi-hop entity queries measurably fail. |
| [Generative Agents](https://arxiv.org/abs/2304.03442) | Observation, reflection, and planning each materially contributed in ablations. | Storing a complete experience stream is noisy and costly for a personal assistant. | Preserve raw privacy-filtered episodes briefly, reflect in the background, and retrieve only bounded relevant records. |
| [LongMemEval](https://arxiv.org/abs/2410.10813) | Evaluates extraction, multi-session reasoning, temporal reasoning, updates, and abstention; reports a substantial sustained-interaction degradation. | It is an evaluation framework, not a drop-in production store. | Use its five abilities as Ren's regression-test categories. |
| [LongMemEval-V2](https://arxiv.org/abs/2605.12493) | Adds static state, dynamic state, workflow knowledge, environment gotchas, and premise awareness for experienced agents. | Full runbooks can increase latency and token use. | Store verified Operator successes/failures as compact procedure and gotcha records, retrieved only when relevant. |

## Implemented three-agent topology

```mermaid
flowchart LR
    U["User"] --> P["Presence: voice and intent"]
    P -->|"durable job"| O["Operator: tools and verification"]
    P -->|"completed exchange"| DB["Ren Core SQLite + FTS5"]
    O -->|"verified outcome"| DB
    DB --> Q["Durable memory inbox"]
    Q --> M["Memory: silent curator"]
    M -->|"structured propose / complete / fail"| DB
    DB --> B["Always-ready briefing.md"]
    DB -->|"bounded context query"| P
    DB -->|"bounded context query"| O
```

The agents do not freely message one another. Every cross-role handoff has a typed local contract:

- Presence → Operator: durable job id, goal, constraints, context, state, verification.
- Presence → Memory: completed privacy-filtered exchange referenced by immutable memory id.
- Operator → Memory: terminal verified outcome referenced by immutable memory id.
- Memory → store: source-grounded structured facts using stable subject/key slots, then inbox acknowledgement.
- Store → Presence/Operator: bounded ranked context separated into memory, durable work, and volatile desktop observations.

This hub-and-spoke design prevents feedback loops. Memory never sees its own proposed record as a new inbox event. It cannot speak, click, type, browse, control the avatar, delegate jobs, or access the clipboard. Full-control mode does not expand the Memory role.

## Memory Curator contract

For each trigger the Memory agent must:

1. Call `ren.memory.inbox.claim`.
2. Inspect all claimed source records.
3. Query existing context only if needed to identify a stable slot or contradiction.
4. Propose only durable evidence-backed identity, preference, relationship, decision, commitment, project-state, procedure, or verified-pitfall records.
5. Use a consistent `subject` and `memory_key` for changeable facts. A changed value supersedes the earlier record without erasing its history.
6. Call `ren.memory.inbox.complete` for every id, including no-op items.
7. Call `ren.memory.inbox.fail` when correct processing is impossible.

Claims are at-least-once and idempotent. A repeated claim returns the same unfinished batch. Disconnects and restarts return unresolved items to pending. Three failed attempts quarantine the item as failed instead of creating an infinite cloud loop.

## Data policy

- Automatic input is limited to already privacy-filtered completed Presence exchanges and terminal Operator outcomes.
- Credentials, OTPs, payment information, tokens, secrets, and high-sensitivity exchanges are rejected before enqueueing.
- Raw short-term exchanges expire under the existing retention policy; curated durable facts keep evidence and provenance.
- `ren.db` is the source of truth. `%REN_DATA%\memory\briefing.md` is regenerated atomically and is safe to delete/rebuild.
- Cloud memory must be disabled and cleared independently on Presence, Operator, Memory, and Research so Ren's local ledgers remain authoritative.
- The Memory agent is not granted screen or desktop context. A window title is never treated as user intent or a personal fact.

## Retrieval limitation and future path

NVIDIA's wrapper pattern is the ideal retrieval contract: retrieve before every model call and inject context without relying on the model. That exact guarantee is unavailable while XiaoZhi owns the remote STT/LLM request and Ren participates only as an MCP tool provider. The present build uses the strongest honest approximation:

- automatic local capture after every completed user exchange;
- background semantic curation by a dedicated agent;
- a mandatory `ren.context.query` instruction for every meaningful Presence turn;
- a mandatory query after Operator claims work that may depend on history;
- bounded results so prompts do not fill with irrelevant history.

If XiaoZhi later exposes a pre-inference hook, or Ren moves the conversational model behind its own gateway, insert `ren.context.query` output automatically before inference. No database redesign is required.

## Evaluation plan

Before calling memory reliable, maintain a local test corpus with expected answer, evidence ids, and whether Ren should abstain. Score at least:

1. Exact extraction: name, preference, decision, commitment.
2. Multi-session reasoning: facts split across distant sessions.
3. Temporal reasoning: old value versus current value, and when it changed.
4. Update handling: corrected preferences and superseded project state.
5. Abstention/premise awareness: no answer when evidence is absent or the question assumes a false event.
6. Workflow recall: verified successful procedure.
7. Gotcha recall: a prior failure that should change the next plan.
8. Privacy: secrets never appear in the inbox, FTS index, briefing, or cloud prompt.
9. Resilience: disconnect during claim, restart, duplicate delivery, and three failures.

Track capture rate, curation completion rate, failed/quarantined count, correct-retrieval@k, citation/evidence correctness, stale-fact rate, abstention accuracy, added latency, and briefing size. Do not select a memory library or model from stars or vendor benchmark claims alone; run the Ren corpus against it.

## XiaoZhi setup

1. In the XiaoZhi console, create a third separate agent named **Ren Memory**.
2. Select English and a model that reliably supports MCP/function tools. Its voice does not matter because Ren never plays this channel.
3. Disable and clear XiaoZhi cloud memory for this agent.
4. Paste the complete contents of `config/personas/memory.md` into Role Introduction and save.
5. In Ren Control Center → Agents → Memory, request the six-digit code.
6. Enter that code in the XiaoZhi console and bind it specifically to **Ren Memory**.
7. Wait for `[READY] Memory connected; curation tools ready`.
8. Say a stable fact to Presence, then verify Memory's tool-call count increases and `%REN_DATA%\memory\briefing.md` is updated.

Never bind the Memory code to Presence or Operator: each role has a distinct Windows-protected device/client identity.
