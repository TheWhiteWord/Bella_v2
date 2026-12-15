# Memory State of the Art for Bella

**Date:** 15 December 2026  
**Prepared by:** Researcher  
**Scope:** A single-user, local, voice-in/voice-out Python/asyncio assistant (llama-swap, Gemma-4-E2B with an 8k-token context, streaming TTS, ~0.1 s STT, local `nomic-embed`).  
**Status:** Findings for owner review. No vault/knowledge-base writes were made.

---

## 1. How findings were gathered

### 1.1 What I did

I surveyed the public state of the art for conversational memory in single-user personal assistants, with emphasis on small local models and small contexts. The work was documentary and source-based:

- **Repository metadata and maintenance:** GitHub REST API for license, stars, pushed/updated timestamps, latest releases, and default branch; `git ls-remote` for default-branch HEAD commits.
- **Primary source/code:** raw GitHub files for mem0's extraction prompts and add pipeline, mem0's documentation, Letta's documentation, Graphiti/Zep documentation and benchmark page, and the A-MEM/FlexA-Mem/SimpleMem repositories.
- **Papers and benchmark documentation:** arXiv abstracts/HTML for A-MEM, Sleep-time Compute, SimpleMem, FlexA-Mem, TiMem, HiGMem, H-MEM, and the 2026 agent-memory survey; ACL/arXiv pages for LoCoMo and LongMemEval; the mem0 and Zep benchmark pages.
- **Reverse-engineering synthesis:** the `llm-memory-research` GitHub Pages site and its 2026 survey report, including its own stated limitations.

I did **not** run any memory system end-to-end, did not run a local 8k-model benchmark, and did not use Bella's private conversation data. Where I say "measured," I mean read from a primary source, repository API, or raw code, or read dataset statistics from the benchmark documentation — not a system benchmark I executed.

### 1.2 Evidence labels used below

- **MEASURED** — read from the repository API, raw source, documentation, or paper text; or read from dataset statistics. This is not an independent benchmark run.
- **REPORTED** — an author's or vendor's claim under their own harness, model, retrieval budget, or judge; not independently replicated here.
- **INFERRED** — a design recommendation, estimate, or interpretation for Bella. It has not been tested.

Cross-system benchmark numbers are especially unreliable: they differ in retriever depth (`top_k`/`top_200`), answer/judge models, tokenization, whether metadata and timestamps count, and whether the system is OSS or managed. I flag those differences rather than pretending the numbers are directly comparable.

### 1.3 Key limitations

- Vendor benchmarks are often **managed-platform** results, not OSS results. Mem0 states that its scores reflect managed-platform proprietary optimizations and that OSS users should expect directionally similar but not identical gains.
- Many benchmarks use a **top-200 retrieval budget** or other generous depths. For an 8k context, that is not a realistic operating point; the relevant question is accuracy at 200–600 tokens of retrieved memory, not 200 memories.
- Several 2026 arXiv papers are very recent and may be revised. Their code may be research-grade, lightly starred, or unlicensed.
- The `llm-memory-research` 2026 survey report explicitly says it was generated from arXiv abstracts and derivative summaries rather than a full primary read of every section; its taxonomy is useful as a map, not as proof.
- ChatGPT/Claude memory details come from reverse engineering and observational experiments, not official documentation. They can change without notice.
- No conclusion here should be treated as a Bella acceptance test. A small internal evaluation on Bella-like voice transcripts is still required.

---

## 2. Bottom line

1. **Phase 1 should be a rolling thread summary plus recent chat messages, not a vector database.** Keep an append-only transcript, summarize only older turns into a 250–400-token prose block, and refresh it during idle time. This is the lowest-risk way to respect the persona-first budget and the "natural prose, no mechanics" principle.
2. **Phase 2 should be atomic facts with a validity/supersession layer, not a generic vector DB or a graph database.** Store one fact per row, keep the raw transcript, embed facts with `nomic-embed`, and use SQLite plus a local vector index (or brute force for a single user). Recall every turn, cap retrieved facts by **tokens** (roughly 200–400), and render them as 2–4 natural prose sentences.
3. **Borrow mechanisms, not frameworks.** Useful: Letta's bounded always-in-context blocks; mem0's single-pass fact extraction and async idle writes; Graphiti's bi-temporal invalidation; SimpleMem's semantic compression; FlexA-Mem's write-once/budget-aware rendering. Avoid: mem0's default ADD-only accumulation without a current-state view, Letta's full agent OS and XML block format, Graphiti's graph-database weight for one user, and any top-200 retrieval budget.
4. **LoCoMo and LongMemEval are smoke tests, not acceptance criteria.** They are mostly multi-session, 115k–1.5M-token benchmark suites with strong judges and generous retrieval budgets. They can tell you whether a memory idea is catastrophically broken; they cannot tell you whether a small local voice assistant is good.

---

## 3. Per-approach research

### 3.1 The `llm-memory-research` reverse-engineering synthesis

**What it is.** The `llm-memory-research` site (author Lin-Guanguo; GitHub Pages at `lin-guanguo.github.io/llm-memory-research`) summarizes how consumer AI and coding tools implement memory. Its December 2025 "Memory Summary" is based substantially on Manthan Gupta's reverse-engineering of ChatGPT and Claude. A 2026 survey report (`memory-survey-2026.research.md`, last updated 2026-04-15) synthesizes a 47-author arXiv survey, "Memory in the Age of AI Agents: Forms, Functions and Dynamics" (arXiv:2512.13564), plus the site's own mem0/Letta/Graphiti/Hindsight/MemOS/Mastra/Supermemory notes. (MEASURED: read from the site and GitHub report.)

**ChatGPT (observed behavior).** Four layers:
1. Session metadata (device, location, usage patterns; ephemeral).
2. User memory: explicit long-term facts, about 33 facts in the reverse-engineering example.
3. Recent conversations summary: a lightweight digest of past chat titles and snippets.
4. Current session: a sliding window of full messages.

Key finding: **no vector database and no RAG at runtime**; pre-computed summaries and facts are injected directly. Extraction is background/async and does not block the conversation. The trade-off is a fixed token cost and limited capacity. (REPORTED/observed; ChatGPT does not publish these details.)

**Claude (observed behavior).** Four layers:
1. Static system prompt.
2. User memories: long-term facts in an XML-like format.
3. Conversation history: a rolling window plus on-demand tools.
4. Current message.

Tools include `conversation_search` (semantic search of past conversations), `recent_chats` (time-based retrieval), and `memory_user_edits` (explicit memory management). Claude reports a total context budget around 190k tokens, with a token-based rolling window. Retrieval is selective/tool-based, so cost is variable and depends on the model choosing when to search. The reverse-engineering notes describe explicit user edits and background/implicit updates. (REPORTED/observed.)

**Coding CLIs.** Claude Code stores JSONL under `~/.claude/projects/` with a plaintext summary in the same file; Codex stores JSONL under `~/.codex/sessions/` with encrypted JWT compression; Gemini CLI uses a new JSON file per compression with server-side storage. The synthesis emphasizes that most memory management is explicit user commands ("remember this") rather than fully autonomous extraction, and that coding agents sit in the simplest corner of the memory design space. (REPORTED/observed.)

**mem0 and Letta as described by the synthesis.**
- mem0: two-stage LLM pipeline (extract facts, compare with existing, decide ADD/UPDATE/DELETE), dual vector + graph storage, session scoping (`user_id`, `agent_id`, `run_id`), LLM-based deduplication/conflict resolution. This is the older/v2-style description; current mem0 docs describe a v3 single-pass ADD-only algorithm with memory linking (see below).
- Letta: three-tier memory — core (always in context), recall (searchable conversation history), archival (vector storage) — with self-editing tools and virtual-context paging. The synthesis notes agent types including a sleep-time agent for background memory management. (REPORTED/read from the synthesis; current docs are more detailed.)

**What maps onto a small local model.**
- **Maps well:** ChatGPT's always-injected summary plus sliding window. This is essentially Phase 1: a compact summary of older turns plus the last N messages, with no vector database. It is predictable, low-latency, and easy to bound.
- **Maps with caution:** Claude's tool-based retrieval. It is efficient when the model reliably knows what to search, but a small chat model may not choose well, and a tool call adds latency and failure modes. For Bella, retrieving a small set every turn (or on a cheap trigger) is usually more robust than asking the model to decide whether to search.
- **Does not map well:** 190k-token context budgets, manually curated ~33-fact profiles, server-dependent encrypted compression, and agent-managed block editing with many tools. These assume a larger model, a hosted platform, or both.
- **Also useful:** the observation that production systems are often simpler than the "RAG" narrative. For Bella, the best design may be a hybrid: a small always-injected profile/summary plus a compact fact store with cheap retrieval — not a full agent OS.

**The 2026 survey's taxonomy.** "Memory in the Age of AI Agents" organizes memory along three axes: **Forms** (token-level, parametric, latent), **Functions** (factual, experiential, working), and **Dynamics** (formation, evolution, retrieval). Its placement exercise notes that production coding agents cluster in the simple token-level/flat/factual corner; mem0 is planar (facts plus optional entity graph), while Graphiti/Zep is hierarchical (temporal knowledge graph). It also notes that the survey's benchmark section is a catalog rather than a critique and that the taxonomy has no cost model. (MEASURED/read from the 2026 report, which itself flags these limitations.)

**Takeaway.** The reverse-engineering synthesis supports a deliberately simple architecture for Bella: a small stable profile, a rolling summary, recent chat messages, and — later — a compact fact store. The elaborate "agent OS" and "graph memory" patterns are not required for one user with an 8k model.

---

### 3.2 mem0 (open source)

**Fact sheet**

| Item | Finding |
|---|---|
| Architecture | Memory layer between app and model. `add()` extracts facts with an LLM, deduplicates/embeds, extracts entities, and writes to a SQL store (facts/metadata), a vector store (embeddings), and an entity store. `search()` embeds the query, runs hybrid semantic/BM25/entity retrieval, applies filters/reranking, and returns memories. The application decides what to inject. (MEASURED: docs + source) |
| Current algorithm | v3-style single-pass, ADD-only extraction: one LLM call whose "sole operation is ADD"; optional `linked_memory_ids` to connect a new fact to related old ones. Inputs include a profile summary, last k messages, recently extracted memories (up to 20), existing memories, new messages, observation date, and current date. v2 was extract → compare → ADD/UPDATE/DELETE, with a separate LLM round-trip per candidate. (MEASURED: `mem0/configs/prompts.py:468-472`, `:1016-1061`; `mem0/memory/main.py:881`, `:944`, `:624-641`) |
| Version/SDK churn | Python SDK v2.2.1 and Node SDK v3.3.1 were released together on 2026-09-25. Docs describe v3 as the current algorithm, but issues discuss v2 ADD-only behavior and v2.0.0's lack of semantic conflict resolution. Pin the SDK version and read the extraction prompt; do not rely on the major-version label alone. (MEASURED: GitHub releases; GitHub issues #4896 and #5867) |
| Recall injection | mem0 does **not** inject memories into the model. `search()` returns text/metadata/timestamps; the host app formats them. Official examples may show formatted blocks, but those are application choices. Bella should build its own prose renderer. (MEASURED: docs) |
| Recall token cost | Vendor benchmark at `top_200`: LoCoMo 92.5 with mean 6,956 tokens/query; LongMemEval 94.4 with 6,787; BEAM 1M 64.1 with 6,719; BEAM 10M 48.6 with 6,914. (REPORTED: mem0 Memory Evaluation page, managed platform, ±1 CI.) An independent SimpleMem harness reports ~980 tokens/query for mem0 (REPORTED: SimpleMem paper). The gap is mostly retrieval depth/harness. At 8k, top-200 is not viable; cap by tokens. |
| Storage footprint | The mem0 paper measures Mem0 at ~7k tokens per conversation, Mem0g at ~14k (graph memories), and raw full conversation at ~26k; it reports Zep's graph at >600k tokens per conversation. (REPORTED/read from arXiv:2504.19413.) These are store-footprint estimates, not recall injection. |
| Extraction timing | Async/idle: platform `add()` returns `PENDING` with an event id and does extraction server-side; the app can respond before extraction finishes. Extraction can use prior context (last k, existing memories) to resolve coreference and avoid duplicates. (MEASURED: docs; source) |
| Storage requirements | SQL + vector + entity stores; memories accumulate. v3 ADD-only means facts are not overwritten or deleted automatically; counts grow. Expiration dates are supported. Graph memory is native on the platform (entities linked across memories); OSS uses configurable stores. (MEASURED/REPORTED: docs) |
| Update/collision | v3 stores both old and new facts and links them; retrieval uses links plus recency/relevance to surface the current memory. v2 had explicit LLM-driven UPDATE/DELETE but required a separate round-trip per candidate. Contradictory preferences can remain in the store; if the old fact ranks higher, retrieval is ambiguous. Maintainers describe both persisting as intentional to preserve history; explicit `update`/`delete` is the correction path. (MEASURED: source; REPORTED: issues #4896/#5867 and maintainer responses) |
| License | Apache-2.0. (MEASURED: GitHub API) |
| Maintenance | ~70.5k stars; default branch HEAD `50d6f4435b39a94fcc410fc25b45e237849d3bc5`; main pushed 2026-12-11; latest releases 2026-09-25 (Python v2.2.1, Node v3.3.1). Very active. (MEASURED: GitHub API) |

**Architecture in more detail.** Mem0's core loop is: user input → retrieve relevant memories → enrich the LLM prompt → generate response → store new memories. It positions itself as a memory layer, not an agent framework. The extraction prompt is explicit and evidence-bound: it tells the extractor to extract from both user and assistant messages, attribute facts to "User" or frame assistant recommendations in the user's context, avoid vague characterizations and generic acknowledgments, and produce self-contained, contextually rich statements. The v3 prompt is ADD-only but can link new memories to existing ones, which is a compromise: the old fact is preserved, but the system has a graph of related memories to help retrieval decide what is current. (MEASURED: `mem0/configs/prompts.py`.)

**Recall injection.** Mem0's API returns memory records; the application decides the prompt. This is architecturally good for Bella because it keeps injection under Bella's control. The risk is that examples and third-party integrations show formatted blocks or bullet lists. Bella should not copy those. A simple, safe renderer is:

> Sam usually takes oat milk in coffee and lives in Seattle. Lately they have been planning a trip to Lisbon in June and want quiet walks rather than crowded museums.

That is natural prose, no tags, no IDs, no "memory:" mechanics.

**Token overhead.** The most important number is not the vendor's 6,956; it is the operating point. At `top_200`, mem0 can spend most of an 8k context on retrieved memories before the user's turn. The SimpleMem harness's ~980 tokens is more plausible for a small assistant, but it still leaves little room for a long summary and recent turns. For Bella, set a hard token budget for retrieved facts (e.g., 200–400 tokens) and drop lower-ranked facts before dropping the current turn. If mem0's default `top_k` is 200, override it explicitly.

**Update/collision in practice.** The v3 design preserves history, which is good for temporal reasoning ("used to live in Austin" vs "now lives in Seattle") but bad for a small model that may read both and confuse them. Bella needs a current-state view: either (a) let the retriever/renderer prefer newer, linked facts and phrase older ones with time qualifiers, or (b) maintain a separate "current profile" table updated by explicit correction logic. Do not rely on the model to infer which of two contradictory facts is newer. If the user says "I moved from Austin to Seattle," the extractor should supersede the Austin fact with a Seattle fact dated to that turn, and the old fact should be marked historical, not equally salient.

**What to borrow / not borrow.**
- Borrow: single-pass extraction; entity linking; hybrid retrieval; async idle writes; explicit `update`/`delete`; expiration.
- Do not borrow by default: ADD-only accumulation without a current-state layer; top-200 budgets; managed-platform scores; tag-like examples; assuming the OSS SDK behaves exactly like the platform.

---

### 3.3 Letta / MemGPT

**Fact sheet**

| Item | Finding |
|---|---|
| Architecture | MemGPT/Letta is an agent-memory OS: a message buffer, core memory (blocks always in context), recall memory (searchable conversation history), and archival memory (vector storage of explicit knowledge). The prompt is compiled from database state each request; a prompt template/Jinja can format it. (MEASURED: docs) |
| Core-memory blocks | A block has a label, description, value, and character limit. Blocks are always visible, prepended to the prompt in an XML-like format (e.g., `<memory_blocks><persona>...<human>...`), and can be read-only or agent-editable via tools (`memory_replace`, `memory_insert`, `memory_rethink`). Shared blocks are possible. `value` replacement is a full overwrite; concurrent last-write-wins. Recommended limits: <50k characters per block, <20 blocks per agent. Archival memory: 300 tokens per passage, unlimited passages. Files: 5MB, <100 files. (MEASURED: Letta docs) |
| How blocks are injected | Letta compiles the prompt with block values included every turn. Archival/recall retrieval is agent-initiated via tools (`archival_memory_search`, `conversation_search`-like tools), so the model decides when to fetch. The framework/server handles persistence and prompt assembly. (MEASURED/REPORTED: docs) |
| Recall token cost | No published standard. Core blocks are always in context; the API ceiling is 50k chars per block (~12.5k tokens) and 20 blocks, which is a platform limit, not a budget for an 8k model. Archival passages are capped at 300 tokens each. For Bella, 2 blocks of 150–300 tokens are more realistic than 50k-char blocks. (INFERRED from docs) |
| Extraction timing | Agent tools during conversation; sleep-time agents/dreaming in the background. Letta 0.7.0 introduced sleep-time agents: a primary agent and a background sleeper agent sharing memory blocks; the sleeper can edit the primary's core memory. It runs every N steps (default 5 in third-party documentation), and can use a stronger model for sleep. In 2026, Letta moved toward MemFS (a git-backed memory filesystem), with `system/` files in the system prompt every turn and other files read on demand; dreaming uses background subagents to review recent conversations and update memory after N steps or compaction. (MEASURED/REPORTED: docs and blog posts) |
| Storage | Letta server/agent runtime, MemFS git repository, archival vector store, files. It is a full platform/framework, not a drop-in library; deployment and operational weight are significant. (MEASURED: repo/docs) |
| Update/collision | Blocks are last-write-wins; agent or sleeper edits overwrite the whole block. There is no built-in bi-temporal validity or automatic contradiction resolution. Read-only blocks protect policies; shared blocks need coordination. Bad consolidation can persist: a wrong "dream" becomes part of the block the primary agent trusts. (MEASURED/REPORTED: docs; commentary) |
| License | Apache-2.0. (MEASURED: GitHub API) |
| Maintenance | ~25.7k stars; default branch HEAD `8816d3a8516893bfdc0fa14bfb1235226012e295`; main pushed 2026-10-18; latest tagged release 0.16.8 (2026-05-14), with 0.16.7 on 2026-03-31 and earlier monthly releases. Docs describe 2026 MemFS/dreaming features, so the tag is behind the main branch. Very active, but it is also a platform/product; OSS may not mirror every SaaS feature. (MEASURED: GitHub API/releases) |

**The block idea, and how heavy Letta is.** Letta's core contribution is the abstraction: split context into bounded, labeled, persistent units that are always visible, versus searchable external memory. That idea is cheap to borrow. Letta's implementation is heavy: an agent runtime, memory filesystem (now git-backed), archival store, tool loop, optional sleep-time/dreaming subagents, and often a server/platform. For Bella, you do not need the framework to get the benefit. You need:

- A `persona` block (who Bella is).
- A `human`/profile block (stable facts about the owner).
- Possibly a `threads`/summary block (current thread summary).
- A raw transcript store for recall and rebuild.

Render those as natural prose in the system prompt, not Letta's XML-like block syntax. Letta's XML-like format is useful evidence that labeled blocks work, but its markup is exactly the kind of mechanic Bella's principles say the model should not see.

**Weight and operational fit.** Letta is designed for stateful agents with rich tooling, multi-agent coordination, and server-side memory. For a single-user local assistant, that is more system than Bella needs. The sleep-time/dreaming ideas are useful, but they assume a reliable model for consolidation and a robust audit/rollback story. A small Gemma-4-E2B may produce "bad dreams" (wrong or over-compressed summaries) more easily than a frontier model. Letta's own later work warns that bad dreams are worse than no dreams and that effective dreaming currently relies on stronger models. (REPORTED: Letta blog posts.)

**Evidence.** Letta/MemGPT is the origin of the block/paging idea and has a research paper (MemGPT) and product docs. Its LoCoMo "filesystem agent" score of 74.0 appears on a public results dataset sourced to a Letta blog; I have not independently verified that number. The sleep-time compute paper reports ~5x reduction in test-time compute on Stateful GSM-Symbolic/AIME, with mixed agentic results and predictability dependence. (REPORTED.)

**What to borrow / not borrow.**
- Borrow: bounded always-in-context blocks; separate persona vs profile vs thread; background consolidation; read-only policy blocks; the idea of compiling the prompt from persistent state.
- Do not borrow: the full agent OS, XML block markup, agent-managed free editing, 50k-char block limits, server dependency, and the assumption that a small model can safely be the dreamer.

---

### 3.4 Newer 2025–2026 approaches

This section covers work with at least some public evidence (paper, benchmark, or code). I separate author-reported results from design inference. Several are research systems, not production-ready for Bella.

#### 3.4.1 A-MEM: agentic memory with linked notes (NeurIPS 2025)

**Architecture.** A-MEM (Wujiang Xu et al., arXiv:2502.12110, NeurIPS 2025) draws on the Zettelkasten method. When a new memory is added, the system generates a note with structured attributes: content, contextual description, keywords, tags, and an embedding. It finds historically similar notes, creates links, and lets the new memory trigger evolution/updating of existing notes' contextual representations and attributes. Storage is a note store plus embeddings and links (the reference implementation uses ChromaDB). (MEASURED: paper/abstract and repo README.)

**Recall.** Retrieval is similarity-based over notes, returning content/metadata; the application injects. SimpleMem's harness reports ~1,200+ tokens/query for A-Mem. LoCoMo scores vary by protocol: 48.4 in the Mem0 paper, and 59.64 in a later LoCoMo-Plus comparison using GPT-4o. These are not directly comparable. Construction is expensive: SimpleMem reports 5,140.5 s per sample for A-mem on LoCoMo-10 (REPORTED). (REPORTED.)

**Extraction timing.** On write: one or more LLM calls to generate the note/keywords/tags, analyze historical notes, create links, and evolve existing notes. This is a write-time cost, not a read-time cost. (MEASURED: paper/repo.)

**Storage.** Notes, embeddings, links; grows over time. The paper emphasizes dynamic organization and memory evolution, not temporal validity windows. (MEASURED: paper.)

**Update/collision.** Memory evolution updates/refines existing notes and attributes when a new memory is integrated. This can overwrite or reshape prior context. There is no explicit supersedes/validity policy in the abstract; historical raw content may or may not be preserved depending on implementation. (REPORTED/partially measured.)

**License/maintenance.** MIT. Code: `WujiangXu/A-mem` (reproduction, 1,027 stars, main 2026-10-28, no release) and `WujiangXu/A-mem-sys` (usable memory system). Research-grade. (MEASURED: GitHub API.)

**What to borrow.** Linked notes plus preservation of raw content; the idea that a note should carry context, keywords, and links, not just a vector. **What not to borrow.** Per-write LLM evolution and linking for a small local assistant is expensive; the small model may not reliably update old notes. For Bella, a simpler "new fact supersedes/links to old fact" rule in code is more predictable.

#### 3.4.2 SimpleMem: semantic lossless compression (ICML 2026)

**Architecture.** SimpleMem (Jiaqi Liu et al., arXiv:2601.02553, ICML 2026) has three stages: (1) semantic structured compression — sliding windows of dialogue, LLM-based semantic density gating, and a unified de-linearization pass that resolves coreference, anchors times to ISO-8601, and atomizes dialogue into self-contained facts; (2) online semantic synthesis — related facts within the session are merged into higher-density entries before commit; (3) intent-aware retrieval planning — the LLM infers search intent and retrieves across dense, lexical (BM25), and symbolic metadata indexes, then unifies results. (MEASURED: paper.)

**Recall.** Multi-view retrieval with adaptive depth; the paper reports ~531 tokens/query for SimpleMem on LoCoMo (GPT-4.1-mini), vs ~980 for Mem0 and ~16,900 for full-context approaches. LoCoMo average F1: 43.24 for SimpleMem, 34.20 for Mem0, 18.70 for full context; temporal F1 58.62 vs 48.91. Construction is 92.6 s/sample vs 1,350.9 s for Mem0 and 5,140.5 s for A-mem; total time 480.9 s vs 1,934.3 s. (REPORTED: SimpleMem paper, LoCoMo-10, GPT-4.1-mini.)

**Extraction timing.** During write/online: the compression and synthesis happen as dialogue arrives, not in a separate background sleep. The paper describes online synthesis as intra-session. (MEASURED: paper.)

**Storage.** Compact, multi-view indexed units (dense + sparse + symbolic metadata). The paper does not, in the sections I read, specify a detailed bi-temporal contradiction policy; temporal anchoring and timestamps are part of extraction. Treat the collision behavior as not fully verified. (INFERRED/partially measured.)

**License/maintenance.** MIT. `aiming-lab/SimpleMem`: ~3.9k stars, main 2026-07-24, release v0.3.0 (2026-05-21). Active research code. (MEASURED: GitHub API.)

**What to borrow.** Semantic compression and online synthesis; multi-view retrieval; explicit token accounting. **What not to borrow.** The pipeline assumes a capable model for gating/synthesis and a benchmark harness; the gating/synthesis may be too heavy or too hallucinatory for Gemma-4-E2B. Also, its headline numbers use GPT-4.1-mini, not Bella's model.

#### 3.4.3 FlexA-Mem: budget-adaptive agentic memory (arXiv, October 2026)

**Architecture.** FlexA-Mem (Wujiang Xu et al., arXiv:2610.33274, submitted 2026-10-23) writes each unit of history once into an immutable store: raw text, a short record (≤80 words), retrieval fields (keywords/tags/description), an embedding, links to the three most similar prior notes, and optional line pieces for BM25. At read time it renders a compact timeline of records and fills the remaining budget by "fit-or-degrade": show the most relevant units at raw text, excerpt, or record resolution, depending on what fits; it can also do piece recovery via BM25 across the whole history. A timeline merge uses one LLM call when the timeline grows too long. The design deliberately avoids rewriting notes and avoids LLM calls for ordinary recovery. (MEASURED: paper/HTML.)

**Recall.** Budget-bound by construction. The paper reports AppWorld challenge gains at 4k (+11.5% over the second-best method) and +12.2% over A-Mem-with-summary on 147 unused tasks; on LongMemEval and LoCoMo it matches a dedicated keyword retriever that writes no memory, while LLM-written memory falls behind at tight budgets. The timeline carries task completion; recovery mainly saves steps and decides accuracy on exact facts. (REPORTED: paper.)

**Extraction timing.** One LLM call per unit when it leaves the recent window (agent units up to ~1,000 tokens; reader spans up to ~2,000 tokens). Raw text is preserved; records are compact. Merging uses an LLM call only when the timeline is too long. (MEASURED: paper.)

**Storage.** Immutable raw units + records + embeddings + links + pieces. Grows, but never overwrites; merging loses detail from the timeline while preserving raw text for recovery. (MEASURED: paper.)

**Update/collision.** Notes are never rewritten; later calls recover detail from raw text. The paper does not present a general fact-contradiction/validity policy; it is designed for history/agent traces, not necessarily a user profile with "current preference" semantics. (INFERRED/partially measured.)

**License/maintenance.** MIT. `WujiangXu/Flex-Amem`: 9 stars, main 2026-10-28, no release. Very recent research code. (MEASURED: GitHub API.)

**What to borrow.** This is the closest blueprint I found for Bella's constraints: write once, keep raw text, compact records, links, and a budget-aware renderer that adapts to the actual context window. It directly addresses the "memory must leave room for the actual turn" principle. **What not to borrow.** The unit sizes, BM25 piece recovery, timeline merging, and agent/reader mode split are research machinery; for Bella, a simpler version (facts + recent transcript + token cap) may be enough.

#### 3.4.4 Hierarchical summaries: TiMem, HiGMem, H-MEM, MemoryOS (2025–2026)

These are the "hierarchical summary" family. They differ in granularity and mechanism, but the common idea is: store raw episodes, create higher-level summaries/events, and route retrieval from coarse to fine.

- **TiMem** (arXiv:2601.02845, 2026): a Temporal Memory Tree that consolidates raw observations into progressively abstracted persona representations, with semantic-guided consolidation and complexity-aware recall. Authors report 75.30 on LoCoMo and 76.88 on LongMemEval-S, with 52.20% fewer recalled tokens on LoCoMo. Code: `TiMEM-AI/TiMEM`, no license asserted, 193 stars, main 2026-11-01, no release. (REPORTED/read from abstract; code metadata MEASURED.)
- **HiGMem** (arXiv:2604.18349, 2026): a two-level event-turn memory. Turns carry raw dialogue plus metadata; event nodes group turns into narrative units with summaries and fact sheets. LLMs use event summaries as semantic anchors to decide which turns are worth reading. Authors report the best F1 on four of five LoCoMo categories, adversarial F1 improving from 0.54 to 0.78 over A-Mem, and an order of magnitude fewer turns retrieved. Code: `ZeroLoss-Lab/HiGMem`, MIT, 8 stars, main 2026-04-22, no release. (REPORTED/read from abstract; code metadata MEASURED.)
- **H-MEM** (arXiv:2507.22925, 2025): a four-level hierarchy (domain, category, memory trace, episode) with positional index routing and layer-by-layer retrieval. Authors report improvements of 14.98 F1 and 12.77 BLEU-1 over five baselines on LoCoMo, including 1.5B–7B models. No code/license details were checked here. (REPORTED/read from abstract.)
- **MemoryOS** (EMNLP 2025): short/mid/long-term storage with dialogue-chain FIFO updates and segmented pages; authors report +48.36 F1 and +46.18 BLEU-1 over baselines on LoCoMo with GPT-4o-mini. (REPORTED/read from abstract.)

**What to borrow.** A two-level hierarchy is enough for Bella: a stable profile (who the user is) and a per-thread summary (where the conversation is), with the raw transcript underneath. Event summaries can help for multi-turn threads. **What not to borrow.** Four-level trees, complex consolidation pipelines, and research-only/no-license code are overkill for one user with 8k. These systems also report strong numbers on LoCoMo, which is a poor fit for Bella's actual use (see §3.5); treat the numbers as evidence that hierarchy can help long-dialogue recall, not as proof of voice-assistant quality.

#### 3.4.5 Sleep-time compute and dreaming

**The paper.** Lin et al., "Sleep-time Compute: Beyond Inference Scaling at Test-time" (arXiv:2504.13171, April 2025; UC Berkeley and Letta). The idea: separate a stable context `c` from a query `q`; while idle, use the LLM to rewrite/pre-compute `c'`; at query time, answer with a smaller test-time budget. On Stateful GSM-Symbolic and Stateful AIME, it reduced test-time compute needed for the same accuracy by ~5x; more sleep raised accuracy by up to 13% (GSM-Symbolic) and 18% (AIME); on Multi-Query GSM-Symbolic, amortizing sleep compute cut average cost per query by up to 2.5x. The agentic SWE case study was mixed: at low test-time budgets it used up to ~1.5x fewer test-time tokens, but at high budgets test-only compute could be better. Benefits depend on query predictability. (REPORTED/read from paper.)

**Letta's implementation.** Sleep-time agents (Letta 0.7.0) run a primary agent and a background sleeper agent that share memory blocks; the sleeper can edit the primary's core memory asynchronously. Later 2026 work describes MemFS/git-backed memory, dreaming subagents that review recent conversations and update memory after N steps or compaction, and a move toward client-side subagents/git worktrees. Letta's FrontierMemory study (Dec 2026) reports dreaming improving end-task performance and cost versus raw trajectory search (up to 1.4x more performant and 1.5x cheaper), but notes that good dreams rely on frontier models and that "bad dreams" are worse than no dreams. (REPORTED/read from Letta blog posts and third-party documentation.)

**SimpleMem/FlexA-Mem relation.** SimpleMem's online synthesis happens during the write, not during idle. FlexA-Mem merges timeline records with an LLM call when the timeline grows. These are consolidation mechanisms, not the full sleep-time compute setting (no query anticipation, no separate sleeper agent). (MEASURED/INFERRED.)

**What to borrow for Bella.** Idle consolidation is plausible for cross-thread profile updates and long-term summaries, especially if Bella has genuine idle time (STT silence, no TTS output). But the small model is not a frontier dreamer. Use conservative extraction, versioned summaries, explicit audit/rollback, and a rule that a new summary must be validated before it replaces the old one. Do not let an unvalidated background write silently overwrite a good summary. Measure whether idle consolidation improves next-turn answers on Bella's own transcripts; if it does not, skip it.

---

### 3.5 Benchmarks: LoCoMo, LongMemEval, and fit for Bella

#### LoCoMo

**What it is.** "Evaluating Very Long-Term Conversational Memory of LLM Agents" (Maharana et al., ACL 2024; arXiv:2402.17753). Ten conversations, each with roughly 600 turns and ~16k tokens (the Mem0 paper says ~26k; token counts differ by tokenizer/accounting), spread over up to 32–35 sessions. The conversations are between two people, generated with LLM agent architectures and grounded in personas/temporal event graphs, then verified/edited by human annotators; some include images. The public release has 1,986 questions: 841 single-hop, 282 multi-hop, 321 temporal, 96 open-domain, and 446 adversarial; most reports use 1,540 non-adversarial questions. Tasks are question answering (F1), event summarization (ROUGE/FactScore), and multimodal dialog generation. (MEASURED: paper/repo/README; secondary summaries for some counts.)

**How it is used.** Systems are given the conversation history (or retrieved observations/summaries) and answer questions; scores are F1, often with an LLM judge in newer reports. The paper reports human 87.9, GPT-4-turbo with 4k context 32.1, GPT-3.5-turbo-16k 37.8, and top-5 observations 41.4; long-context and RAG improve over base but remain well below human. Later vendor/self-hosted reports range widely (e.g., Mem0 92.5, Zep 94.7, SimpleMem 43.24, A-Mem 48.4/59.64 depending protocol), which shows how much the harness matters. (REPORTED; mixed primary/secondary.)

**Known weaknesses.** The conversations are two-person, synthetic-persona dialogues, not a single user's life. Questions include adversarial/abstention cases. The answer key has been reported to contain errors (one secondary audit cites ~6.4% wrong), and judge/answer-model choices change scores. The benchmark is also large enough that top-200 retrieval or long-context models can dominate. (REPORTED/secondary; the audit claim is not independently verified here.)

#### LongMemEval

**What it is.** "LongMemEval: Benchmarking Chat Assistants on Long-Term Interactive Memory" (Wu et al., ICLR 2025; arXiv:2410.10813). 500 human-curated questions across seven types: single-session-user (70, including 6 abstention), single-session-assistant (56), single-session-preference (30), multi-session (133, including 12 abstention), temporal reasoning (133, including 6), knowledge update (78, including 6), and 30 false-premise/abstention questions total. Histories are user–assistant chats, LLM-simulated and human-edited. LongMemEval-S has ~115k tokens per question (~40 sessions); LongMemEval-M has ~500 sessions (~1.5M tokens). An oracle variant includes only evidence sessions. The paper uses a GPT-4o judge (>97% human agreement in meta-evaluation) and reports Recall@k/NDCG@k for retrieval. It finds commercial assistants and long-context LLMs show a ~30% accuracy drop across sustained interactions; state-of-the-art commercial systems reach 30–70% in a much simpler setting. (MEASURED: paper/repo; secondary summaries for counts.)

**How it is used.** A system processes the history sequentially, then answers after all sessions; it must extract facts, reason across sessions, handle temporal/knowledge-update questions, and abstain when information is absent. The benchmark is designed to test online memorization, recall, updating, and reasoning, not just needle retrieval. (MEASURED: paper.)

**Known weaknesses.** Histories are very long (115k–1.5M tokens), synthetic personas, and LLM-simulated chats; the judge is strong; the benchmark rewards either huge context or sophisticated retrieval. It is not a voice assistant, a single-user deployment, or an 8k-context test. (REPORTED/INFERRED.)

#### Are they a good fit for Bella?

**Mostly no, as acceptance benchmarks.** Both are multi-session benchmark suites with long histories (16k–26k tokens per LoCoMo conversation; 115k–1.5M tokens per LongMemEval question). Bella's chat model has an 8k context. Running the standard settings would require retrieval or truncation; the "full context" and "oracle" columns do not reflect Bella. The benchmarks also do not measure:

- streaming TTS latency or first-audio delay;
- STT errors, barge-in, interruptions, or mid-turn corrections;
- a single user's long-term relationship and privacy/retention;
- token cost per turn at a small model's real prompt budget;
- proactivity quality or user annoyance;
- behavior when facts contradict, expire, or are corrected.

**What they are good for.** As smoke tests and question-type checklists: multi-session reasoning, temporal reasoning, knowledge update, abstention, adversarial questions. If a memory design fails on basic multi-session recall or knowledge updates, that is a warning. But a high score with a 7k-token retrieval budget or a frontier judge is not evidence that Bella will work.

**Recommended use.** Build a small internal eval first: 10–20 simulated sessions, 100–200 turns, with known facts, deliberate contradictions, corrections, abstentions, and a few proactivity cases. Measure: correct use of the newest fact, false-memory rate, token cost per turn, p95 latency, and whether the assistant asks for clarification instead of guessing. You can also run a small subset of LoCoMo/LongMemEval questions with an 8k budget and Gemma-4-E2B to see whether retrieval beats last-10-turns, but treat the result as a sanity check, not a leaderboard.

---

## 4. Comparison table

| Approach | Recall token cost (reported / measured) | Storage | Update / collision policy | Extraction timing | License | Maintenance (last commit / release) |
|---|---|---|---|---|---|---|
| **mem0 (v3-style)** | Vendor top-200: ~6,700–7,000 tokens/query (LoCoMo 6,956; LME 6,787; BEAM ~6,700–6,900). SimpleMem harness: ~980. Store: ~7k tokens/conversation (Mem0g ~14k). | SQL facts/metadata + vector store + entity store; grows; ADD-only; expiration supported; graph memory native on platform. | v3 ADD-only: new fact stored, old preserved, linked via `linked_memory_ids`; retrieval uses links/recency/relevance. Explicit `update`/`delete` for corrections. v2 had LLM UPDATE/DELETE but per-candidate round-trip. Contradictions can both surface; maintainers call history preservation intentional. | Async after response; platform returns PENDING; extraction can use prior context; idle-friendly. | Apache-2.0 | ~70.5k stars; HEAD `50d6f44`; main 2026-12-11; releases 2026-09-25 (Python v2.2.1 / Node v3.3.1). Very active. |
| **Letta / MemGPT** | No published standard. Core blocks always in context; API limit <50k chars/block (~12.5k tokens), <20 blocks; archival 300 tokens/passage. For Bella, 2×150–300-token blocks is a sane design. | Agent runtime + MemFS git-backed memory + archival vector store + files; full platform/framework; heavy. | Blocks last-write-wins; full value overwrite; agent/sleeper edits; no built-in temporal validity or automatic contradiction resolution; read-only blocks for policies; bad consolidation can persist. | Agent tools during conversation; sleep-time agent/dreaming background; default every N steps (third-party docs say 5); 2026 MemFS/dreaming subagents; can use a stronger sleep model. | Apache-2.0 | ~25.7k stars; HEAD `8816d3a`; main 2026-10-18; latest tag 0.16.8 (2026-05-14); docs/2026 features ahead of tag. Active; platform/OSS gap. |
| **A-MEM (NeurIPS 2025)** | ~1,200+ tokens/query (SimpleMem harness). LoCoMo 48.4 (Mem0 paper) or 59.64 (LoCoMo-Plus/GPT-4o) — not comparable. Construction ~5,140 s/sample (SimpleMem harness). | Notes with content/context/keywords/tags + embeddings + links (ChromaDB in reference); grows; no explicit temporal validity. | Memory evolution updates/refines existing notes and attributes when integrated; can overwrite/reshape prior context; no general supersedes/validity policy in the abstract; history preservation depends on implementation. | On write: LLM note generation, link analysis, evolution of existing notes; expensive per write. | MIT | A-mem 1,027 stars; HEAD `f9a173de`; main 2026-10-28; no release. A-mem-sys also MIT. Research code. |
| **SimpleMem (ICML 2026)** | ~531 tokens/query (GPT-4.1-mini, LoCoMo-10) vs ~980 Mem0 vs ~16,900 full context. Construction 92.6 s/sample; total 480.9 s/sample. | Compact multi-view units (dense + BM25 + symbolic metadata); compressed; grows; detailed bi-temporal collision policy not fully verified in the sections read. | Online synthesis merges related facts within session; dedup/gating; detailed contradiction/validity behavior not fully verified; temporal anchoring in extraction. | During write/online; compression and intra-session synthesis as dialogue arrives; not a separate idle sleep. | MIT | ~3.9k stars; HEAD `db80b6a`; main 2026-07-24; release v0.3.0 (2026-05-21). Active research code. |
| **FlexA-Mem (arXiv Oct 2026)** | Budget-bound (e.g., 4k AppWorld); no single token number. Renders records + raw/excerpt recovery to fit the budget; no LLM call for ordinary recovery. | Immutable raw units + short records (≤80 words) + embeddings + links + BM25 pieces; grows; never overwrites; timeline merging. | Notes never rewritten; raw preserved; merging loses timeline detail but recoverable; no general fact-contradiction/validity policy; designed for history/agent traces. | One LLM call per unit when it leaves the recent window; merging LLM call when timeline grows; ordinary recovery is rule-based. | MIT | 9 stars; HEAD `37ba0ce`; main 2026-10-28; no release. Very recent research code. |
| **Graphiti / Zep** | Vendor: LoCoMo 94.7 with 5,760 tokens/query and 155 ms p95; LongMemEval 90.2 with 4,408 tokens and 162 ms p95; auto-search 86.5% with 2,680 tokens. Mem0 paper: Zep graph store >600k tokens/conversation. | Temporal context graph (entities, relationships, episodes, observations) on Neo4j/FalkorDB/Neptune (or Zep/Konig); >600k tokens/conversation per Mem0 paper; heavy. | Bi-temporal edges: valid/invalid times, learned-at, source/provenance; new facts invalidate old ones while preserving history; point-in-time queries; hybrid vector/BM25/graph retrieval; no LLM reranker in the cited design. | Continuous/incremental ingestion; entity/edge extraction and background processing; not necessarily real-time for every write (Mem0 paper reports latency/availability issues). | Apache-2.0 | ~33.6k stars; HEAD `7a8efd5`; main 2026-12-15; release mcp-v1.1.5 (2026-11-24). Very active. |
| **TiMem (2026)** | 75.30 LoCoMo / 76.88 LongMemEval-S; 52.20% fewer recalled tokens on LoCoMo (author-reported). No single token count. | Temporal Memory Tree; hierarchical temporal consolidation; code license not asserted. | Temporal-hierarchical consolidation; latest persona representation; complexity-aware recall; detailed conflict semantics not fully verified. | Consolidation across hierarchy; background/offline-style (paper framing); code/release not available. | No license asserted | 193 stars; HEAD `7e05ffd`; main 2026-11-01; no release. Research code. |
| **HiGMem (2026)** | Best F1 on 4/5 LoCoMo categories; adversarial 0.54→0.78 over A-Mem; order of magnitude fewer turns; no single token count. | Two-level event-turn memory: turns + event summaries/fact sheets; links; MIT. | Event summaries anchor/merge turns; raw turn layer preserves detail; detailed contradiction semantics not fully verified. | LLM event-summary generation and turn metadata; retrieval uses event anchors to select turns. | MIT | 8 stars; HEAD `f275072`; main 2026-04-22; no release. Research code. |

**Reading the table.** The token-cost column is deliberately messy because the systems are measured under different budgets. The robust conclusion is: always-injected blocks (Letta) and top-200 retrieval (mem0/Zep vendor settings) can consume thousands of tokens; compact retrieval (SimpleMem/FlexA-Mem-style) can be hundreds; full transcript replay is 16k–26k+ tokens. For Bella, the exact number matters less than the cap: memory must be budgeted in tokens and must yield to the current turn.

---

## 5. What this means for Bella

### 5.1 Translating the design principles into implementation rules

- **Memory reaches the model as natural prose.** All injected memory should be 2–6 sentences of ordinary third-person prose. No XML, JSON, Markdown tables, memory IDs, scores, or "memory:" labels. Internal extractor/renderer data can be structured; the model-facing text cannot.
- **The model's world is persona + a faithful transcript.** The summary must not invent facts, add opinions, or smooth over uncertainty. If the source does not support a detail, omit it. Keep the raw transcript so any summary can be audited or regenerated.
- **Conversation history is chat messages, not one blob.** Recent turns should remain alternating user/assistant messages. The summary is an additional context block for older turns, not a replacement for the transcript format.
- **Mechanics must be self-explanatory, not a paragraph of instruction.** Do not tell the model "use the memory tool," "here is your database," or "remember that..." as a command. Write context that reads like background: "Sam usually takes oat milk in coffee and lives in Seattle." The model should infer relevance. Policy and mechanics belong in code.
- **Persona-first token budget.** Persona first, then stable profile, then summary, then recent turns, then the current turn. Reserve generation tokens. Hard-cap memory by tokens and drop lower-priority memory before truncating the actual turn.

### 5.2 Phase 1 recommendation: rolling summary

**Goal.** Replace the current "last 10 turns" cutoff with a compact summary of older turns, while keeping recent chat messages and the raw transcript.

**Architecture (simple, local, no vector store in Phase 1).**

1. **Raw transcript log.** Append-only JSONL or SQLite table: `turn_id`, `session_id`, `started_at`, `speaker`, `text`, `sequence`, `attachments` (if any). Write the raw turn before any summarization. This is the source of truth and enables rollback/rebuild.
2. **Thread summary record.** One row per thread/session: `summary_version`, `summary_text`, `source_turn_range` (e.g., turns 1–40), `created_at`, `model`, `prompt_version`, `status` (draft/validated/active), `parent_version`.
3. **Summary generator.** A background asyncio task, triggered after ~6 new user turns or after a period of idle (e.g., 5 minutes of no STT/TTS activity), or on graceful shutdown. Input: existing summary + last K turns (e.g., 12–20) + any current profile facts. Output: 150–300 words (roughly 250–400 tokens), third-person, factual, no new facts beyond the transcript, preserve names/numbers/dates/commitments, note open loops ("still needs to book the train").
4. **Validation.** Before activating a new summary: non-empty; not a verbatim copy of the input; within token budget; no tags/JSON; key entities/numbers from the source preserved (heuristic check); no contradictory statement to the active summary unless explicitly sourced. If validation fails, keep the old summary and log the failure. A new summary should never be active while the old one is still needed for recent turns.
5. **Injection.** Order: persona → stable profile (if any) → rolling summary → recent turns → current turn. Render the summary as 2–4 short prose paragraphs, with a minimal natural lead-in such as "Earlier, we discussed..." rather than a "Memory:" tag. Recent turns remain chat messages. Example:

   > Earlier, we talked about a trip to Lisbon in June. You want quiet walks and prefer avoiding crowded museums. The last plan was a Tuesday morning.
   >
   > Recent conversation:
   > user: ...
   > assistant: ...
   > user: ...

   The labels "Earlier" and "Recent conversation" are natural prose cues, not markup. Avoid XML-like blocks or bullet lists of facts.

6. **Fallback.** If no summary exists, use the last 10 turns. If the summary is stale (source_turn_range does not cover recent turns), either refresh it or append a short "since the summary" note. If the summary generator is unavailable, degrade to last 10–15 turns; never lose recent turns.
7. **Storage/backup.** Keep the summary and transcript in local files/SQLite with versioning and backups. Summary text should be human-readable and diffable. If the summary is corrupted, rebuild from the transcript.
8. **Evaluation.** Build 30–50 real-ish voice conversations with known summary needs. Measure: summary faithfulness (no invented facts), coverage of open loops, token cost, added latency, and whether the assistant uses details that the last-10 baseline would miss. Ablate: last 10 turns only vs summary+last 10 vs summary only. Keep the raw transcript for audit.

**What not to do in Phase 1.** Do not use a single global summary of all history; do not summarize on every turn; do not let the small model freely rewrite its own persona; do not use a vector store or graph database yet; do not inject bullet-point fact lists; do not let a summary replace the recent transcript.

**Why this fits the principles.** It is prose, it preserves chat messages, it is persona-first, it is self-explanatory, and it has a small, measurable token cost. It also gives Phase 2 a baseline: you can tell whether fact retrieval adds value beyond a good summary.

### 5.3 Phase 2 recommendation: facts + vector recall

**Goal.** Capture durable facts during idle/correction moments, retrieve them every turn, and use them in natural prose — while handling contradictions explicitly and keeping the context budget.

**Architecture (recommended).**

1. **Raw transcript store.** Same append-only log as Phase 1, with turn IDs and timestamps. Never delete raw turns solely because a fact was extracted.
2. **Fact store.** SQLite table of atomic facts, one durable fact per row:
   - `fact_id`, `text` (one complete, self-contained sentence), `created_at`, `valid_from`, `valid_to` (NULL for current), `superseded_by`, `source_turn_ids`, `entities`/`keywords`, `embedding`, `confidence`, `status` (current/historical/superseded).
   - A separate `fact_events` table: created, merged, corrected, superseded, expired, with timestamps and reasons. This is the audit trail.
   - Use `sqlite-vec` (or a local brute-force cosine over a few thousand facts) for embeddings. A single user with thousands of facts does not need a separate vector database; SQLite is simpler, transactional, and backup-friendly. If the fact count grows large, add a local index (FAISS/hnswlib) rather than a server.
3. **Extractor.** A background asyncio worker, triggered by idle (e.g., 20–30 s of silence and no TTS output), after N turns, or immediately after an explicit correction ("no, I meant..."). It reads the transcript window since the last extraction plus recent facts. It emits 1–3 atomic facts per window, each a complete sentence with pronouns resolved and dates anchored. It should exclude chit-chat, ephemeral states, opinions about the assistant, and anything not explicitly stated or clearly implied. Internal output can be structured (JSON lines); the stored `text` must be natural prose. Use the same chat tokenizer for prompt budgeting; use `nomic-embed` for fact embeddings.
4. **Deduplication and collision.** For each new fact:
   - Exact/near-duplicate (high embedding similarity, same subject/attribute): merge/update the existing fact; do not create a duplicate.
   - Contradiction (same subject, incompatible value; e.g., "lives in Austin" vs "moved to Seattle"): supersede the old fact — set `valid_to` to the new fact's `valid_from`, set `superseded_by`, keep the old row as history. The new fact is current.
   - Refinement/addition (e.g., "likes coffee" then "likes oat milk"): add a new preference fact or merge into a more specific fact, depending on semantics; do not blindly delete the broader fact if it may still be true in other contexts.
   - Ambiguous: keep both with lower confidence, or ask the user for clarification if the ambiguity affects an important action. Log the decision. Prefer the later explicit statement when both are in the same window.
   - Corrections in voice: if the user interrupts or says "actually," extract immediately or at the end of that turn; do not wait for the idle batch. This is important because voice conversations have mid-turn corrections.
5. **Recall.** Every turn, build a query from the current user utterance plus the recent summary and perhaps the last assistant response. Embed the query, retrieve top ~20–50 facts, then filter/rerank:
   - Exclude historical facts unless the query is explicitly about the past or the query mentions a time.
   - Prefer current facts; use `valid_to`/supersession to avoid injecting an old value as current.
   - Rerank by embedding score, recency, confidence, and simple entity/lexical overlap.
   - Cap by tokens (e.g., 200–400 tokens). If the cap is exceeded, drop lower-priority facts; never truncate the current turn.
   - Deduplicate against recent turns: if a fact comes from the last N turns, prefer the recent transcript and omit the fact to avoid contradiction/duplication.
6. **Prose rendering.** Convert selected facts into 2–4 natural sentences, grouped by theme, with time qualifiers when needed. Examples:
   - Current: "Sam lives in Seattle and usually takes oat milk in coffee."
   - Historical: "Sam used to live in Austin before moving to Seattle in 2025."
   - Mixed: "Sam is planning a trip to Lisbon in June and prefers quiet walks over crowded museums."
   Do not include fact IDs, similarity scores, or "according to memory." If a fact is uncertain, phrase it cautiously or omit it. If two facts conflict and you cannot resolve them, do not present both as equally true; ask a clarifying question or use the current/newer one and flag uncertainty in code, not in a mechanic-heavy prompt.
7. **Injection order.** Persona → stable profile/current facts → rolling summary → recent turns → current turn. If facts duplicate recent turns, drop the facts. Keep a hard total input cap (e.g., 3,000–3,500 tokens) and a generation reserve (e.g., 1,000–1,500 tokens). Calibrate with the actual chat tokenizer; the embedding tokenizer is different.
8. **Proactivity.** Keep proactivity in a separate policy engine, not the chat model. Use facts to trigger safe behaviors: time-aware greetings, follow-ups on open loops, and a "you still there?" check after a long silence with a pending task. Define rate limits (e.g., max one unsolicited message per hour/day), time windows, and consent requirements for reminders. The model should receive a short natural situation line, not a rules paragraph. Example: "It is 8:10 and you usually start the day with a plan." The policy engine decides whether to speak; the model just responds naturally.
9. **Storage/retention/privacy.** Local SQLite/files; encrypted at rest if the owner wants; regular backups; export/delete support. Decide retention: raw transcript maybe 90 days or longer; facts maybe until the owner deletes them or they expire. Facts that are never reinforced can be archived, not silently deleted. Be explicit about what is stored (health, financial, family, location) and what is not. Single-user does not mean no privacy risk.
10. **Sleep-time/idle consolidation.** Use idle time for cross-thread consolidation: merge duplicate facts, update the stable profile, refresh the rolling summary, and prune/archival low-value items. Keep it versioned and auditable. Validate before overwriting. If the small model's consolidation is unreliable, do deterministic merges only and leave summarization to a higher-quality offline pass (if available). Measure whether it improves next-turn answers; do not assume it does.

**Token budget example for Phase 2 (calibrate with the real tokenizer).**

| Block | Target tokens |
|---|---|
| Persona/system | 150–300 |
| Stable profile/current facts | 100–250 |
| Rolling summary | 200–400 |
| Recent turns | 800–1,500 |
| Current turn | 50–200 |
| Generation reserve | 1,000–1,500 |
| **Total** | **~2,300–3,950** |

This leaves headroom in an 8k window for state/tool/edge cases. If the model needs more recent turns, raise the recent-turn cap before raising the memory cap. Memory should be the thing that gives, not the user's turn.

**What to borrow / not borrow.**
- Borrow: atomic facts with validity/supersession (Graphiti idea, simplified); write-once raw preservation + budget-aware rendering (FlexA-Mem idea, simplified); semantic compression/online synthesis (SimpleMem idea, if the small model can do it reliably); async idle extraction (mem0/Letta pattern).
- Do not borrow: mem0's default ADD-only accumulation without a current-state view; Letta's full agent OS/XML blocks; Graphiti's graph database and >600k-token store for one user; top-200 retrieval; any system that requires a frontier model for routine extraction/consolidation.

### 5.4 How this maps to the design principles

| Principle | Bella implementation | Anti-pattern to avoid |
|---|---|---|
| Natural prose, no tags/markup | Renderer converts facts/summary to 2–6 sentences of prose; no XML/JSON/IDs/scores | `<memory>`, `[fact id=3]`, bullet lists of metadata |
| Model world = persona + faithful transcript | Raw transcript source of truth; summary validation; no invented details; time qualifiers | "Memory says..." mechanics; summaries that smooth over uncertainty; global blob |
| Chat messages, not one blob | Recent turns remain user/assistant messages; summary only for older turns | Replacing the last 10 turns with one opaque paragraph |
| Mechanics self-explanatory | Policy/extraction in code; prompt reads as background | "Use the memory tool"; "Remember that..." instructions; rule paragraphs |
| Persona-first token budget | Hard token caps; drop memory before the current turn; reserve generation | top-200 retrieval; injecting 7k tokens; truncating the user's turn |

### 5.5 Recommended sequence and evaluation

1. **Phase 1.0:** raw transcript + last 10–15 turns (baseline). Measure latency/tokens.
2. **Phase 1.1:** rolling thread summary + recent turns, idle refresh, validation/rollback. Ablate against baseline on 30–50 conversations.
3. **Phase 2.1:** raw log + atomic fact extraction + SQLite fact table with validity/supersession. No retrieval yet; log extractions and audit them.
4. **Phase 2.2:** every-turn retrieval + prose renderer + token cap. Ablate: summary only vs summary+facts vs facts+recent. Measure correct use of new facts, contradiction handling, false memories, token cost, p95 latency.
5. **Phase 2.3:** proactivity policy (separate engine), rate limits, consent. Measure annoyance/false triggers.
6. **Phase 2.4:** idle consolidation/sleep-time only if 2.2 shows a clear benefit. Start deterministic merges; add LLM consolidation only with validation/rollback.

**Metrics.** Fact recall/precision on a labeled set; contradiction accuracy (does it use the new value?); abstention/false-memory rate; token cost per turn; p95 first-audio latency; summary faithfulness; proactivity precision/recall and user annoyance. Use the same model, tokenizer, and retrieval budget for ablations. Do not compare against vendor numbers with top-200/frontier judges.

**Benchmark smoke tests.** If you use LoCoMo/LongMemEval, run a small subset with an 8k budget and Gemma-4-E2B, report the retrieval budget and judge, and treat results as sanity checks. Use their question types (multi-session, temporal, knowledge update, abstention, adversarial) to build the internal set.

---

## 6. Open questions for the owner

1. **What facts matter, and what must never be stored?** Which domains (work, health, family, finances, location, schedules, preferences) are in scope? Are there hard exclusions or consent rules?
2. **Retention and deletion.** How long should raw transcripts and facts be kept? Can the owner export/delete everything? What should happen after a "reset" or new device?
3. **Proactivity policy.** When is an unsolicited message acceptable? Maximum per hour/day, time windows, consent for reminders, and when "you still there?" is appropriate vs annoying?
4. **Model allocation.** May extraction/summary use the same Gemma-4-E2B, or a separate small model? Is a larger local model available offline for consolidation? What quality/error rate is acceptable?
5. **Latency/SLO.** What p95 first-audio latency can the owner tolerate? Is 8k total context or 8k input plus output? How many tokens should memory get vs generation?
6. **Conflict behavior.** When the user contradicts a stored fact, should Bella update silently or ask? What about ambiguous changes ("I'm busy lately")? Who is authoritative when a summary and a fact disagree?
7. **Summary scope.** Should the summary be per-thread only, or should it include a cross-thread profile? How much personal context should be visible in every prompt? What should the owner be able to inspect/edit?
8. **Voice corrections.** How should mid-turn corrections ("no, I meant...") be captured? Should extraction interrupt the idle worker, and what if the user corrects twice?
9. **Storage/operations.** Where on disk, encrypted or not, backup cadence, and behavior if the fact store/vector index is corrupted? Who monitors extraction failures?
10. **Evaluation.** Is the owner comfortable with a small internal eval rather than LoCoMo/LongMemEval? What would "good enough" look like: fact accuracy, latency, naturalness, proactivity acceptance?

---

## 7. Appendix: sources, pins, and evidence notes

### 7.1 Repository pins (as of 2026-12-15)

| Repository | License | HEAD / release | Last commit / notes |
|---|---|---|---|
| `mem0ai/mem0` | Apache-2.0 | HEAD `50d6f4435b39a94fcc410fc25b45e237849d3bc5`; releases 2026-09-25 (Python v2.2.1, Node v3.3.1) | main pushed 2026-12-11; ~70.5k stars |
| `letta-ai/letta` | Apache-2.0 | HEAD `8816d3a8516893bfdc0fa14bfb1235226012e295`; latest tag 0.16.8 (2026-05-14) | main pushed 2026-10-18; ~25.7k stars; docs/2026 features ahead of tag |
| `getzep/graphiti` | Apache-2.0 | HEAD `7a8efd5b27a24be9f9e9201568b7d3a09a67a6bf`; release mcp-v1.1.5 (2026-11-24) | main pushed 2026-12-15; ~33.6k stars |
| `WujiangXu/A-mem` | MIT | HEAD `f9a173dec325d84fcc97e7828775c7b241c33466`; no release | main 2026-10-28; ~1,027 stars; reproduction code |
| `WujiangXu/A-mem-sys` | MIT | — | usable memory-system implementation; research code |
| `WujiangXu/Flex-Amem` | MIT | HEAD `37ba0ce2b4d14f6746e819b6a2d728ad74c364f2`; no release | main 2026-10-28; 9 stars; very recent |
| `aiming-lab/SimpleMem` | MIT | HEAD `db80b6a7c591e0ea730a058e9f5fc4eb06572299`; release v0.3.0 (2026-05-21) | main 2026-07-24; ~3.9k stars |
| `ZeroLoss-Lab/HiGMem` | MIT | HEAD `f275072f25323a01a8bff3680edbb34ed97d33be`; no release | main 2026-04-22; 8 stars |
| `TiMEM-AI/TiMEM` | No license asserted | HEAD `7e05ffda855602a378d4f4a45a3e97e1d1ce4cb9`; no release | main 2026-11-01; 193 stars |

### 7.2 Key sources

- mem0 docs: `https://docs.mem0.ai/core-concepts/how-it-works`, `/memory-operations/add`, `/update`, `/search`, `/memory-evaluation`; migration `platform-v2-to-v3`.
- mem0 source: `mem0/configs/prompts.py` (v3 ADDITIVE_EXTRACTION_PROMPT and generator), `mem0/memory/main.py` (`_add_to_vector_store`, linked-memory logic).
- mem0 GitHub: `https://github.com/mem0ai/mem0`; issues #4896 and #5867 on ADD-only/conflict behavior.
- Letta docs: `https://docs.letta.com/v1-sdk/memory/memory-blocks`, `/archival-memory`, `/context-hierarchy`; agent SDK memory/dreaming pages; Letta blog posts on sleep-time compute, context repositories, and the next phase.
- Graphiti/Zep: `https://github.com/getzep/graphiti`, `https://help.getzep.com/graphiti/`, `https://getzep.com/research/memory-benchmarks/`; arXiv:2501.13956 (Zep temporal knowledge graph).
- A-MEM: arXiv:2502.12110; NeurIPS 2025; `https://github.com/WujiangXu/A-mem` and `A-mem-sys`.
- SimpleMem: arXiv:2601.02553; ICML 2026; `https://github.com/aiming-lab/SimpleMem`.
- FlexA-Mem: arXiv:2610.33274 (2026-10-23); `https://github.com/WujiangXu/Flex-Amem`.
- TiMem: arXiv:2601.02845; `https://github.com/TiMEM-AI/TiMEM`.
- HiGMem: arXiv:2604.18349; `https://github.com/ZeroLoss-Lab/HiGMem`.
- H-MEM: arXiv:2507.22925. MemoryOS: EMNLP 2025, ACL Anthology `2025.emnlp-main.1318`.
- Sleep-time Compute: arXiv:2504.13171 (Lin et al., 2025).
- LoCoMo: arXiv:2402.17753; ACL 2024 `2024.acl-long.747`; `https://github.com/snap-research/LoCoMo`.
- LongMemEval: arXiv:2410.10813; ICLR 2025; `https://github.com/xiaowu0162/LongMemEval`.
- `llm-memory-research`: `https://lin-guanguo.github.io/llm-memory-research/memory.summary/`; 2026 report `memory-survey-2026.research.md` in `https://github.com/Lin-Guanguo/llm-memory-research`; underlying ChatGPT/Claude reverse engineering by Manthan Gupta (`manthanguptaa.in`).
- 2026 survey: "Memory in the Age of AI Agents: Forms, Functions and Dynamics," arXiv:2512.13564.

### 7.3 Evidence notes

- **Measured:** repository metadata/commits/releases via GitHub API; raw mem0 prompt/pipeline source; documentation pages; arXiv paper text/abstracts; benchmark dataset statistics from paper/repo pages.
- **Reported:** all benchmark accuracy/latency/token numbers, especially mem0/Zep/Letta/SimpleMem/FlexA-Mem/TiMem/HiGMem; vendor claims about managed-platform performance; reverse-engineered ChatGPT/Claude behavior; Letta's sleep/dreaming descriptions; the 2026 survey's synthesis.
- **Inferred:** Bella-specific token budgets, the recommendation to use SQLite + fact validity rather than a graph DB, the two-level hierarchy, the proactivity policy design, and the claim that a small local model should not be the primary memory organizer/dreamer. These are design hypotheses, not measurements.

No other files were written, and nothing was saved to the vault or knowledge base.
