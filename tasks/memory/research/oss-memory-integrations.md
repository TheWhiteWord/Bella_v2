# Open-source realtime / voice agent memory integrations: findings for Bella

**Date:** 2026-12-15 (CET)
**Prepared for:** Bella — local Python/asyncio voice assistant, 8k-context chat model, llama-swap on localhost (chat, TTS, STT, `nomic-embed`), single owner.
**Scope:** open-source realtime/voice/conversational agent projects that actually integrate memory, with code-level evidence. Includes the candidates named in the brief and two additional references (Letta, Home Assistant) that are useful for contrast.

## How findings were gathered

- I cloned the repositories at their default-branch HEAD on 2026-12-15 with `git clone --depth 1`, read the actual source (not READMEs), and queried the GitHub REST API for repository metadata. Shallow clones mean history before HEAD was not audited; maintenance is inferred from API timestamps and issue counts.
- Commit hashes inspected: Pipecat `c5cd4774cf6ba50b6d5f604106c029791b7386a1` (2026-12-15); LiveKit `8f235172d6bfc296f5c81406113e96bf067d5760` (2026-12-15); mem0 `50d6f4435b39a94fcc410fc25b45e237849d3bc5` (2026-12-08); TEN `db32b9448193a9e457f754918596c6f6fdbb56cb` (2026-12-15); 0xkaz `840b110a1676700c0aed3c4cb6ec475ab047c20d` (2026-06-09); Yogesh `624e3472ba91b4a1b21a9737c53c39a1e6fc054c` (2026-12-11); Home Assistant `52187346fece5236e1b2523388907d37f33bb5cb` (2026-12-15); Letta `letta-code` `9b88ec6826d327e01bfbbf0dac11a8f2cd542741` (2026-12-15).
- I did **not** run the frameworks, start services, or call paid/LLM APIs. There are no latency, token, or memory-quality measurements. Claims about runtime behaviour are marked **MEASURED (source)** when the exact code path was read; **REPORTED** when it comes from a README/doc/claim not independently exercised; **INFERRED** when it is my design judgment.
- Limitations: some examples require cloud keys (OpenAI, Mem0 cloud, EverMemOS, memU server, PowerMem) and were not executed. The 8k-token budget was not simulated. Shallow clones do not prove long-term maintenance health beyond the API `pushed_at` and open-issue counts.
- Nothing was written to the vault or any knowledge base. This is the only file written for this task.

Evidence key: **MEASURED** = exact file/line read or API field read; **REPORTED** = author/README claim; **INFERRED** = my design recommendation or deduction.

---

## 1. Pipecat (`pipecat-ai/pipecat`)

**Repo state:** BSD-2-Clause; 17,825 stars; 696 open issues; last push 2026-12-15. Python, asyncio, frame-based pipeline. **MEASURED** (GitHub API).

**What it actually ships:** Pipecat core does not have a built-in "personal assistant with memory" persona. It ships a reusable Mem0 memory service (`src/pipecat/services/mem0/memory.py`) plus examples: `examples/rag/rag-mem0.py` (voice/video, Daily/OpenAI/ElevenLabs, cloud or local Mem0), `examples/context-summarization/*` (automatic context compression), and `examples/persistent-context/*` (explicit save/load of raw transcripts, including an OpenAI-Realtime variant). **MEASURED (source)**.

### Memory architecture

- **Facts + vector search via Mem0, wrapped as a frame processor.** `Mem0MemoryService` is a `FrameProcessor` that intercepts `LLMContextFrame`, retrieves memories for the latest user text, inserts them into the context, and schedules a background write of the conversation. **MEASURED (source)** — `memory.py:39`, `:298`.
- **Rolling summary is context compression, not durable memory.** Pipecat's summarizer compresses old context messages into one summary message when token/message thresholds are hit; the summary lives in the active `LLMContext` only and is not persisted to a store. **MEASURED (source)** — `src/pipecat/processors/aggregators/llm_context_summarizer.py:460-516`; `src/pipecat/utils/context/llm_context_summarization.py`.
- **Persistent-context example is raw-transcript save/load, not extraction.** The OpenAI-Realtime example writes the whole message list to `/tmp/pipecat_conversation_<timestamp>.json` and can reload it into the session with `reset_conversation()`. **MEASURED (source)** — `examples/persistent-context/persistent-context-openai-realtime.py:40`, `:73-104`.

### Where extraction happens

- **Mem0 extraction is inside `memory.add()`**, not in Pipecat. Pipecat's service calls `memory_client.add(messages=..., user_id=..., agent_id=..., run_id=...)` in a background thread; Mem0's own LLM extracts facts from the message list. **MEASURED (source)** — `memory.py:177-215`; the example passes the full user/assistant context each turn (`examples/rag/rag-mem0.py:127-137`, pipeline order `user_aggregator → memory → llm`).
- **Pipecat's summary extraction is a dedicated LLM call** triggered by token/message thresholds, with a prompt that asks for key facts, decisions, user preferences, unresolved questions, and action items. **MEASURED (source)** — `src/pipecat/utils/context/llm_context_summarization.py:43-63`, `:280-320`.
- **Save/load is explicit and user/tool driven**, not automatic. The model calls `save_conversation` or `load_conversation`. **MEASURED (source)** — `persistent-context-openai-realtime.py:73-104`.

### How recall reaches the model

- **Insertion into the live context before the LLM**, as a single message at `position=1` (immediately after the system message). With `add_as_system_message=True` the role is `developer` (falls back to `user` for providers without that role). The text is prefixed `Based on previous conversations, I recall:` and each memory is numbered `1. ... 2. ...`. **MEASURED (source)** — `memory.py:262-296`; defaults `:67-72`; example config `examples/rag/rag-mem0.py:133-137`.
- **Personalized greeting at connection** uses `get_memories()` and takes the first three memories, truncating each to 100 characters with `...`, then adds the greeting as a `developer` message. **MEASURED (source)** — `memory.py:124-174`; `examples/rag/rag-mem0.py:96-140`.
- **Summary insertion** is a single `user`-role message with template `Conversation summary: {summary}`, placed after the first system message and before the preserved recent messages. **MEASURED (source)** — `llm_context_summarizer.py:483-497`. Note the oddity: the summary is presented as a user turn, not a system/developer block.
- **No tool-call recall** in the Mem0 service; retrieval is implicit at every `LLMContextFrame`. **MEASURED (source)** — `memory.py:298-340`.

### Storage and dependencies

- Mem0 can run cloud (`MemoryClient`, API key) or local (`Memory.from_config`, local LLM/embedder). The shipped example defaults to cloud Mem0 with `MEM0_API_KEY`; the local path is commented out and expects an Anthropic/OpenAI-style LLM plus an embedder. **MEASURED (source)** — `memory.py:130-145`, `examples/rag/rag-mem0.py:145-175`.
- Transcripts in the persistent-context example are plain JSON files under `/tmp`; no database. **MEASURED (source)** — `:40`, `:73-104`.
- Pipecat itself is dependency-light at the framework level; the memory example adds `mem0ai`, Daily, OpenAI, ElevenLabs, DeepGram. **MEASURED (source/pyproject)** — `examples/rag/rag-mem0.py` imports.

### Maintenance

Active: last commit 2026-12-15, 696 open issues, 17.8k stars. Stars are noise; the fresh commit history and issue volume indicate an active project, but 696 open issues is not a small backlog. **MEASURED** (API).

### Assessment for Bella

The seam is the most borrowable part: a processor that sits between the context aggregator and the LLM, does retrieval on the frame, and writes on the same frame. That is exactly a pre-LLM enrichment hook Bella can implement without Pipecat. **INFERRED.**

But the shipped integration has three concrete problems Bella should not copy:

1. **Duplicate memory messages accumulate.** `_enhance_context_with_memories` inserts a new memory message at `position=1` on every `LLMContextFrame` and never removes or replaces the previous memory message (`memory.py:282-296`). With a persistent context and a new user query each turn, the context grows by a memory block per turn. The `last_query` guard only suppresses an identical query. **MEASURED (source)**; the growth is **INFERRED** from the absence of cleanup and the persistent-context design.
2. **Visible formatting.** Numbered list and the `Based on previous conversations...` prefix are mechanics, not natural prose; Bella's rule forbids tags/markup/mechanics. **MEASURED (source)**; compliance is **INFERRED** as a violation.
3. **Budget and defaults.** 10 memories at a 0.1 similarity threshold is a lot for an 8k model; the example uses 10/0.3. The summary path preserves the system message plus the last 4 messages by default (the example sets 2) and can replace a lot of transcript with one summary, which is good for compression but loses durable facts unless separately stored. **MEASURED (source)**; the 8k-budget consequence is **INFERRED**.

---

## 2. LiveKit Agents (`livekit/agents`)

**Repo state:** Apache-2.0; 15,602 stars; 1,212 open issues; last push 2026-12-15. Python, asyncio, `AgentSession`/RTC. **MEASURED** (API).

**What it actually ships:** LiveKit's voice examples do **not** integrate user memory. I found no `mem0`, Zep, Cognee, or vector-store integration in `examples/`. The closest patterns are (a) document RAG with a persisted LlamaIndex index, and (b) context hygiene when handing context to a sub-agent. **MEASURED (source)** — `grep -ril "mem0|zep|cognee|vector_store" examples` returned only the LlamaIndex RAG files.

### Memory architecture

- **No user memory / no fact store.** Chat context is the transcript; the model gets the current `ChatContext`. There is no automatic extraction, profile, or vector recall of personal facts in the examples. **MEASURED (source)** — absence of memory code in `examples/voice_agents`, `examples/frontdesk`, `examples/hotel_receptionist`.
- **Document RAG example** (`examples/voice_agents/llamaindex-rag/retrieval.py`): per turn, retrieve top nodes from a persisted LlamaIndex vector index and append the node text to the system message with the header `Context that might help answer the user's question:`. This is reference recall over documents, not personal memory. **MEASURED (source)** — `:67-79`.
- **Tool-call RAG variant** (`query_engine.py`): exposes `@llm.function_tool query_info`; the model decides to call it, and the result returns to the model. **MEASURED (source)** — `examples/voice_agents/llamaindex-rag/query_engine.py:31-45`.
- **Chat-engine variant** (`chat_engine.py`): passes the full chat history into a LlamaIndex chat engine; again document/knowledge recall, not user facts. **MEASURED (source)** — `:55-75`.
- **Context hygiene for sub-tasks** (`examples/hotel_receptionist/context.py:8-18`): `speech_only(chat_ctx)` copies the context excluding function calls and handoffs, on the grounds that sub-tasks should see words only, not tool mechanics. This is a useful pattern for any Bella architecture with tools/subagents, but it is not memory. **MEASURED (source)**.

### Where extraction happens

- **Nowhere for personal memory.** There is no post-turn extraction job, no profile update, no idle summarization in these examples. **MEASURED (source)** (absence).
- Document indexing happens offline/at build time (`VectorStoreIndex.from_documents`, persisted to `*-storage` directories). **MEASURED (source)** — `retrieval.py:20-40`.

### How recall reaches the model

- **System-message mutation per turn**: retrieved document text is appended to the system message content (`system_msg.content.append(instructions)`). This is prompt injection of reference material, not a memory block. **MEASURED (source)** — `retrieval.py:69-79`.
- **Tool result** in the query-engine variant: the model invokes `query_info` and receives the query result as a tool message. **MEASURED (source)** — `query_engine.py:31-45`.
- **Full history passthrough** in the chat-engine variant. **MEASURED (source)** — `chat_engine.py:55-75`.

### Storage and dependencies

- LlamaIndex `VectorStoreIndex` persisted to disk (`chat-engine-storage`, `query-engine-storage`, `retrieval-engine-storage`) via `storage_context.persist(persist_dir=...)`; documents loaded from a local `data/` directory. **MEASURED (source)** — `retrieval.py:20-40`.
- No separate user-profile store; chat context lives in the agent/session runtime. **MEASURED (source)** (absence).
- Dependencies: Python, LiveKit Agents, LlamaIndex, optional DeepGram/OpenAI/Cartesia plugins. **MEASURED (source/imports)**.

### Maintenance

Active: last commit 2026-12-15, 1,212 open issues, 15.6k stars. High issue count, but very recent activity. **MEASURED** (API).

### Assessment for Bella

Useful for two things only: (1) the "retrieve per turn and inject into the system message" mechanics, which Bella should adapt to prose and a personal query; (2) the `speech_only` context-hygiene rule if Bella ever uses tools/subagents. Do **not** treat the LlamaIndex example as a memory implementation: it recalls documents, not the owner. **INFERRED.**

---

## 3. TEN framework (`TEN-framework/ten-framework`)

**Repo state:** Apache-2.0 plus Agora additional conditions; 11,273 stars; 284 open issues; last push 2026-12-15. Go runtime with Python/JS extensions; voice/multimodal agent framework. **MEASURED** (API and LICENSE).

**License nuance:** the LICENSE is Apache-2.0 with additional conditions: no hosting the framework/derivative works on end-user devices (including mobile terminals), and no deployment that competes with Agora's offerings. For a local single-owner desktop app this may or may not matter depending on interpretation; it is a real constraint to check before copying code. **MEASURED** (LICENSE text).

**What it actually ships:** the framework core has **no memory integration**. The only memory code is in three example applications under `ai_agents/agents/examples/`:

- `voice-assistant-with-EverMemOS` (EverMemOS cloud/SDK),
- `voice-assistant-with-memU` (memU server/SDK),
- `voice-assistant-with-PowerMem` (PowerMem SDK).

All three share the same control loop: retrieve at each final ASR turn; save the conversation every N turns or after an idle timeout; background save. **MEASURED (source)**.

### Memory architecture

- **External memory service/SDK, not a local store.** EverMemOS: `EverMemOS` API, hybrid search, episodic memories. memU: category/clustered memory with `memorize_conversation` and `retrieve_related_clustered_categories`. PowerMem: `Memory`/`UserMemory` SDK with clustered-category search. **MEASURED (source)** — each example's `memory.py`.
- **Conversation is also kept in the LLM context**; the memory store receives the full user/assistant message list on save. **MEASURED (source)** — `extension.py` `_memorize_conversation` builds `conversation_for_memory` from `llm_exec.get_context()`.

### Where extraction happens

- **In the backend/SDK, not in the TEN extension.** The extension only calls `add`/`memorize` with the message list. EverMemOS marks the last message with `flush: "true"` to trigger extraction; memU calls `memorize` and polls the task status; PowerMem calls `client.add`. **MEASURED (source)** — `memory.py` in each example; `extension.py:425+` (EverMemOS), `:371+` (memU), `:531+` (PowerMem).
- **Trigger timing:** EverMemOS/PowerMem save every `memory_save_interval_turns` (default 5) or after `memory_idle_timeout_seconds` (default 30) of inactivity, and on stop; memU saves every 2 turns (`turn_id % 2 == 0`). Saves are scheduled as background tasks (`asyncio.create_task`) or awaited at stop. **MEASURED (source)** — EverMemOS `extension.py:176-192`, `:316-362`; memU `:142`; PowerMem `:235-248`, `:381-414`; configs `:16-20`.
- **No idle extraction in the middle of a turn**; the timer fires after the assistant has finished and the user has gone quiet. **MEASURED (source)** — idle timer logic.

### How recall reaches the model

- **Retrieval at every final ASR turn**, before queuing the user text to the LLM. EverMemOS/PowerMem take the top 3 results and format them; memU takes related clustered categories and recent memories. **MEASURED (source)** — EverMemOS `:148-158`, `:364-430`; PowerMem `:176-190`, `:481-530`; memU `:118-125`, `:271-305`.
- **The injection is visibly formatted, with tags/headers:**
  - EverMemOS: a single user message `[相关记忆]\n...\n\n[用户问题]\n<query>` (Chinese brackets). **MEASURED (source)** — `extension.py:152-156`.
  - PowerMem: `Memorise:\n- <memory>\n- ...` inside the LLM input. **MEASURED (source)** — `extension.py:513`.
  - memU: `[Related Memory Context]\n...\n\n[Current User Question]\n<query>`, and each category is wrapped in `【name】(Similarity: ..., Memory Count: ...)` with `Summary:` and `- [date] content` bullets. **MEASURED (source)** — `extension.py:121`, `:445-490`.
  This directly conflicts with Bella's "no tags, no markup, no mechanics visible to the model" rule. **MEASURED (source)**; compliance is **INFERRED** as a violation.
- **memU also writes a memory summary into the LLM context at startup as an `assistant`-role message**: `Memory summary of previous conversations:\n\n` + summary, after clearing context. **MEASURED (source)** — `extension.py:416-440`. Using the assistant role for a system-like summary is a quirk; it may be read as the assistant having said it.
- PowerMem generates a personalized greeting when the first user joins (before the greeting is spoken) by calling `_generate_personalized_greeting()`, which retrieves a profile and asks the LLM to produce a 2-3 sentence greeting; it waits up to 10s and falls back to empty. **MEASURED (source)** — `extension.py:133`, `:420-470`; `prompt.py` (`PERSONALIZED_GREETING_TEMPLATE`). EverMemOS uses a static configured greeting; its `get_user_profile` method is defined but never called in the extension. **MEASURED (source)** — `extension.py` (no `get_user_profile` call); `memory.py`.

### Storage and dependencies

- EverMemOS: cloud/SDK API (API key), episodic memory with hybrid search. memU: server/SDK (base URL/API key), category-based memory. PowerMem: local SDK/config, vector + memory store. The examples do not ship a local SQLite/JSON store; persistence is delegated. **MEASURED (source)** — `requirements.txt`, `memory.py`, `config.py`.
- Conversation context is in the LLM runtime; no transcript files. **MEASURED (source)** (absence).

### Maintenance

Active: last commit 2026-12-15, 284 open issues, 11.3k stars. The examples are part of the framework repo and are updated with it. **MEASURED** (API).

### Assessment for Bella

TEN gives the clearest **trigger architecture** for a voice agent: retrieve on each final turn; write on a turn interval **or** an idle timer; background the write; generate a greeting from profile at startup. That is worth borrowing. It also shows the failure modes of a naive implementation: bracket tags, bullets, similarity headers, coarse 5-turn/30s batching, an extra LLM call for the greeting, and a summary injected in the wrong role. **MEASURED (source)**; the recommendations are **INFERRED**.

The license's "no end-user devices" condition is a caution for anything Bella might copy from TEN, independent of memory. **MEASURED** (LICENSE).

---

## 4. mem0 (`mem0ai/mem0`)

**Repo state:** Apache-2.0; 70,529 stars; 1,193 open issues; last push 2026-12-11. Python (OSS client) + TypeScript (`mem0-ts`) + server. **MEASURED** (API).

**What it actually ships:** a memory SDK/library with two runtime modes: the OSS `Memory` class (local LLM/embedder/vector store) and the cloud `MemoryClient` (HTTP API). It is a memory layer, not a voice framework. Its voice examples are thin. **MEASURED (source)**.

### Memory architecture

- **Facts + vector search**, with optional history. OSS `Memory` stores extracted facts in a pluggable vector store (default **Qdrant**) and a local SQLite history DB (`history.db`); embeddings via a configurable embedder; extraction via an LLM. **MEASURED (source)** — `mem0/configs/base.py:30-45`, `mem0/vector_stores/configs.py` (default `qdrant`), `mem0/memory/storage.py`.
- **Cloud `MemoryClient`** sends messages to `/v3/memories/add/` and `/v3/memories/search/`; extraction happens server-side. **MEASURED (source)** — `mem0/client/main.py:321+` (`add`), `:1422+` (`async add`).
- **No rolling-summary phase in the core library**; mem0's extraction prompt includes a "Summary" of the user's profile from prior conversations and "Recently Extracted Memories" for deduplication, but the library does not maintain a separate rolling transcript summary in the way Pipecat does. **MEASURED (source)** — `mem0/configs/prompts.py:468+` (prompt sections); no summary-store code found.

### Where extraction happens

- **One LLM extraction call per `add()` batch**, in `Memory._add_to_vector_store` when `infer=True` (default). The prompt is `ADDITIVE_EXTRACTION_PROMPT`: extract from both user and assistant messages, produce self-contained facts, use a profile summary and recent memories for dedupe/linking, resolve relative dates against an observation date, and skip vague/assistant-meta content. **MEASURED (source)** — `mem0/memory/main.py:881+` (`_add_to_vector_store`), the extraction call around `:900-1040`; `mem0/configs/prompts.py:468+`.
- **If extraction fails, mem0 falls back to saving the raw messages** rather than dropping the turn. **MEASURED (source)** — `mem0/memory/main.py:89-94` (error path: "Save messages even if nothing extracted").
- **`infer=False` stores raw messages directly** (no LLM extraction). **MEASURED (source)** — `mem0/memory/main.py:881-900`.
- **Cloud mode** delegates extraction to the mem0 service; the client only posts messages. **MEASURED (source)** — `mem0/client/main.py:321+`.
- The voice examples do not implement their own extraction; they call `add`/`search`. **MEASURED (source)**.

### How recall reaches the model

- **Core library is retrieval-only**: `search(query, filters, top_k, threshold)` returns memories; the application decides how to inject them. There is no automatic system-prompt injection. **MEASURED (source)** — `mem0/memory/main.py` search API; `mem0/client/main.py` search.
- **Example 1 (tool-call recall):** `examples/misc/diet_assistant_voice_cartesia.py:47-58` defines `get_food_recommendation`, calls `memory_client.search(query=user_query, user_id=user_id, limit=5)`, formats each as `- <memory>`, prepends `Memories about user that might be relevant:` to the user request, and sends that to the voice agent. The model/tool layer decides when to call it. **MEASURED (source)**.
- **Example 2 (bootstrap, not realtime):** `examples/misc/voice_assistant_elevenlabs.py` records a 5-second clip, transcribes with Whisper, runs a CrewAI agent with CrewAI memory configured to mem0, and pre-loads a fixed set of preferences with `memory_client.add`. It is not a realtime streaming loop; it is a scripted demo. **MEASURED (source)** — file `:44-120`.
- **Pipecat's service is the main "automatic injection" consumer** of mem0 (see section 1), but that is Pipecat code, not mem0 core. **MEASURED (source)**.

### Storage and dependencies

- OSS default vector store: Qdrant; pluggable Chroma, pgvector, FAISS, Redis, Milvus, Weaviate, etc. History: local SQLite `history.db`. Embeddings: configurable (local or hosted). LLM: configurable (including local/OpenAI-compatible). **MEASURED (source)** — `mem0/configs/base.py`, `mem0/vector_stores/configs.py`, `mem0/embeddings`.
- Cloud mode: mem0 cloud API + API key; no local store. **MEASURED (source)** — `mem0/client/main.py`.
- For Bella, the relevant detail is that mem0's default Qdrant is an external service; a local-only deployment would need Qdrant/local or another pluggable backend (pgvector/FAISS/sqlite-vec). **MEASURED** (config default); the deployment implication is **INFERRED**.

### Maintenance

Very active: last push 2026-12-11, 1,193 open issues, 70.5k stars. High issue count; large project. **MEASURED** (API).

### Assessment for Bella

mem0 is the best reference for **extraction quality and deduplication**, not for voice plumbing. Its additive prompt is a strong design: one call per batch, self-contained facts, profile summary, recent-memory dedupe, date grounding, and a raw-message fallback. **MEASURED (source)**; the recommendation to borrow the prompt structure is **INFERRED**.

The examples are weak as voice references: one is a scripted 5-second recording with CrewAI, the other is a tool-call food recommender with bullet formatting. Neither is a maintained realtime assistant. **MEASURED (source)**; "weak" is my judgment (**INFERRED**).

---

## 5. 0xkaz/realtime-voice-agent-demo

**Repo state:** MIT; 2 stars; 0 open issues; last commit 2026-06-09 (the initial commit); last push 2026-06-08. Python backend + Next.js frontend. **MEASURED** (API/git).

**Memory: none beyond the in-session transcript.** `_Session` holds `self.history: list[Message]`, initialized with a system prompt and reset whenever the client changes mode/config (`_reset_history`). `_respond` appends the user text and the assistant reply to that list and streams the reply. There is no disk, database, vector store, extraction, or retrieval. A process restart or WebSocket reconnect loses the transcript. **MEASURED (source)** — `backend/app/main.py:156-190`, `:336-375`.

**Where extraction happens:** nowhere. **How recall reaches the model:** the full in-memory history is passed to the LLM each turn (`llm.stream(history)`). **Storage:** memory only. **Dependencies:** Python/FastAPI/WebSocket, adapter STT/TTS/LLM providers (Ollama, Claude, Kimi, etc.), Next.js frontend. **MEASURED (source/imports)**.

**Maintenance:** not maintained for memory: 2 stars, single initial commit, no commits since 2026-06-09. It is a useful reference for realtime transport, sentence streaming, and TTS cascading (the earlier Bella streaming research used it), not for memory. **MEASURED** (git/API); "useful for..." is **INFERRED**.

---

## 6. Yogesh2072/streaming-voice-agent

**Repo state:** MIT; 0 stars; 0 open issues; last commit 2026-12-11; last push 2026-12-11. Python CLI/web streaming voice agent. **MEASURED** (API/git).

**Memory: none beyond the in-session transcript.** The CLI keeps `self.messages = [{"role": "system", "content": settings.system_prompt}]`, appends each user text and each final assistant reply, and passes the list to the chat completions stream. No disk, database, vector store, extraction, or retrieval; restarting the process loses the transcript. **MEASURED (source)** — `src/streaming_voice_agent/cli.py:75`, `:159`, `:193`.

**Where extraction happens:** nowhere. **How recall reaches the model:** the full `messages` list each turn. **Storage:** memory only. **Dependencies:** Python, an OpenAI-compatible local endpoint, web frontend audio worklets. **MEASURED (source/imports)**.

**Maintenance:** tiny (0 stars, 0 issues) but with commits on 2026-12-11; it is a small active-ish project, not a maintained product. Useful for streaming/chunking/audio-buffer patterns (the earlier Bella streaming research used it), not for memory. **MEASURED** (git/API); "useful for..." is **INFERRED**.

---

## 7. Home Assistant Assist (`home-assistant/core`)

**Repo state:** Apache-2.0; 92,892 stars; 4,042 open issues; last push 2026-12-15. Python, Home Assistant core. **MEASURED** (API).

**Memory: no long-term memory in the conversation component.** I sparse-checked-in `homeassistant/components/conversation` and found no memory, vector store, summary, or long-term-memory code. The conversation agent keeps a `ChatLog` per conversation in `hass.data` (`DATA_CHAT_LOGS`), with `content` and `extra_system_prompt`; that is transcript/state for the current conversation, not a durable fact store. `default_agent.py` supplies instructions per agent; there is no automatic fact extraction or embedding recall. **MEASURED (source)** — `homeassistant/components/conversation/chat_log.py:385+`, `__init__.py`, `default_agent.py`; grep for `memory|summary|long.term|vector` in the component returned no hits.

**Where extraction happens:** nowhere. **How recall reaches the model:** the current chat log plus the agent instructions/tools. **Storage:** in-memory chat log per conversation (not a long-term fact store); Home Assistant's recorder may persist events/states elsewhere, but that is not conversation memory. **MEASURED (source)** (with the recorder caveat being **INFERRED** from architecture, not inspected here).

**Dependencies/maintenance:** Python, Home Assistant core; very active (last push 2026-12-15, 4,042 open issues, 92.9k stars). **MEASURED** (API).

**Assessment:** Home Assistant Assist is a strong home-automation voice pipeline, but it is **not** a memory reference. If Bella later integrates with Home Assistant, the Assistant pipeline gives STT/LLM/TTS/intents, not memory. **MEASURED** (absence); the integration note is **INFERRED**.

---

## 8. Letta (`letta-ai/letta-code`) — better architecture reference, not a voice runtime

**Repo state:** Apache-2.0; 25,743 stars (letta-ai/letta); the active code moved to `letta-ai/letta-code`, last commit 2026-12-15. TypeScript/Python agent harness, filesystem-backed memory, tools, CLI/App Server. **MEASURED** (API/files).

**What it is:** a stateful agent platform (formerly MemGPT) with memory stored as Markdown files per agent, not a vector database of conversational facts in the mainstream path. The root `MEMORY.md` is always in context; other memory blocks are Markdown files with frontmatter (`name`, `description`) and are discovered through `MEMORY.md` indexes. There are size caps and a git-based memory repo; edits are committed and take effect in later system prompts, not the current conversation. **MEASURED (source)** — `src/backend/local/initial-memory.ts`, `src/tools/impl/memory.ts`, `src/skills/builtin/letta/maintaining-core-memory/SKILL.md`, `maintaining-deferred-memory/SKILL.md`.

### Memory architecture

- **Core memory vs deferred memory.** Core memory is the editable part of the system prompt: who the agent is, how the user works, critical knowledge needed every turn. Deferred memory is accumulated knowledge/observations stored in files, loaded on demand through directory indexes. The skill explicitly says core memory is "a revision of that prompt, not an append to a log"; edits should sharpen, merge, or replace an existing principle, and a new principle should earn its place only when no existing one can absorb it. **MEASURED (source)** — `maintaining-core-memory/SKILL.md`.
- **Files, not a vector store, for the main path.** `MEMORY.md` is the root index; each subdirectory has its own `MEMORY.md`; files are Markdown with frontmatter and relative links; a directory listing is capped at 10 entries, most recent first. **MEASURED (source)** — `maintaining-deferred-memory/SKILL.md`; `src/tools/impl/memory.ts` (`INDEX = "MEMORY.md"`).
- **Size caps:** default `maxCoreMemoryCharacters` 65,536 total root Markdown; `maxFileCharacters` 20,000 per file; depth limit 2; these are ceilings, and the skill says to move detail to deferred memory rather than raise limits. **MEASURED (source)** — skill text; the pre-commit hook enforcement is **REPORTED** (the skill describes the hook; I did not run it).
- **Provenance lives in git, not in the prompt.** The skill says to leave out provenance (names, dates, quotes, stories) from memory text because message history holds the events and the commit message records why the line changed. **MEASURED (source)** — `maintaining-core-memory/SKILL.md`.

### Where extraction happens

- **Model-driven, not automatic post-turn.** The agent (or the operator) edits memory files through tools; skills guide when to write (a correction or explicit instruction updates a principle; a single ambiguous event does not). There is no automatic fact extractor that writes core memory after each turn in the code I read. **MEASURED (source)** (absence of an automatic extraction path in the memory tools/skills); the "model-driven" characterization is **INFERRED** from the tool/skill design.
- **Deferred memory** is for derived knowledge, not raw transcript; raw interactions belong in message history. **MEASURED (source)** — `maintaining-deferred-memory/SKILL.md`.

### How recall reaches the model

- **Core memory is compiled into the system prompt** from root Markdown files; `MEMORY.md` and block files are rendered with frontmatter descriptions. **MEASURED (source)** — `maintaining-core-memory/SKILL.md` (prompt format); `initial-memory.ts` (file creation).
- **Deferred memory is discovered through indexes and read on demand** by the model/tools; the system prompt lists top-level directories by path, and each `MEMORY.md` lists entries. **MEASURED (source)** — `maintaining-deferred-memory/SKILL.md`.
- **No semantic vector search in the main path**; recall is filesystem/index based (with embeddings possibly elsewhere, not the core mechanism I inspected). **MEASURED (source)** (absence in these files); the "possibly elsewhere" caveat is **INFERRED**.

### Storage and dependencies

- Markdown files in a per-agent memory directory, optional git, `.memfs.config.json` for limits, frontmatter, `MEMORY.md` indexes. TypeScript harness, Python backend/server pieces. **MEASURED (source)**.
- Not a voice runtime; no STT/TTS/real-time loop in the memory code. **MEASURED (source)** (absence).

### Maintenance

Active code repo: last commit 2026-12-15; the original `letta-ai/letta` repo's last push was 2026-10-18 and now points to docs/history, with source in `letta-code`. 25.7k stars. **MEASURED** (API/git).

### Assessment for Bella

Letta is the best **memory discipline** reference in this set, even though it is not voice: separate a tiny always-on core (profile/principles) from a larger deferred store; edit and merge rather than append; cap size; keep raw transcript out of memory; put provenance in version control. That maps directly onto Bella's two phases: phase 1 can be a compact rolling-summary block (core), phase 2 a fact/vector store (deferred), with a small profile block always in context. **MEASURED** (source); the mapping is **INFERRED**.

Do not adopt the Letta harness for a realtime voice assistant; it is a coding/agent CLI with channels, not a low-latency voice pipeline. **MEASURED** (scope); the warning is **INFERRED**.

---

## Comparison table

| Project | Architecture | Extraction timing | Recall injection | Storage | License | Maintenance (last commit / open issues / stars) |
|---|---|---|---|---|---|---|
| Pipecat | Mem0 facts+vector (service); summary = context compression; persistent = raw transcript files | Mem0 extraction on `add` (background write each turn); summary LLM on token/message threshold; save/load explicit tool | Insert retrieved memories as one `developer`/`user` message at position 1 (numbered list); summary as `user` message "Conversation summary: ..."; greeting from `get_memories` | Mem0 cloud or local vector store + embedder; JSON files in `/tmp` for transcripts; in-memory context | BSD-2-Clause | 2026-12-15 / 696 / 17.8k |
| LiveKit Agents | No user memory; document RAG (LlamaIndex) and tool-call RAG; context hygiene for subtasks | None for personal memory; document indexing offline | Retrieved docs appended to system message per turn, or tool result to model | LlamaIndex vector index persisted to disk; chat context in runtime | Apache-2.0 | 2026-12-15 / 1,212 / 15.6k |
| TEN (EverMemOS/memU/PowerMem examples) | External memory service/SDK (episodic/category/clustered); conversation also in LLM context | Backend extraction on save: every 5 turns or 30s idle (EverMemOS/PowerMem), every 2 turns (memU), plus on stop; background | Retrieval each final ASR turn, top 3, injected with bracket tags/bullets/`Memorise:`; memU writes summary as `assistant` message at startup; PowerMem LLM-generated greeting | External services/SDKs; no local store in examples; context in runtime | Apache-2.0 + Agora conditions (no end-user device hosting / no competing deployment) | 2026-12-15 / 284 / 11.3k |
| mem0 | Facts + vector store (default Qdrant) + SQLite history; cloud API mode | OSS: one LLM extraction call per `add` batch (additive prompt, dedupe/link, date grounding); fallback to raw messages on extraction failure; `infer=False` raw. Cloud: server-side | Core library is retrieval-only; app injects. Example uses a tool (`search` limit 5, bullets prepended); Pipecat inserts automatically | Qdrant default, pluggable vector DB; `history.db`; cloud API | Apache-2.0 | 2026-12-11 / 1,193 / 70.5k |
| 0xkaz realtime-voice-agent-demo | None beyond in-session transcript | None | Full in-memory history each turn | Memory only (process/WebSocket scoped) | MIT | 2026-06-09 (initial) / 0 / 2 |
| Yogesh2072 streaming-voice-agent | None beyond in-session transcript | None | Full in-memory `messages` list each turn | Memory only (process scoped) | MIT | 2026-12-11 / 0 / 0 |
| Home Assistant Assist | No long-term memory; per-conversation `ChatLog` + agent instructions | None | Current chat log + instructions/tools | In-memory chat log per conversation (not a fact store) | Apache-2.0 | 2026-12-15 / 4,042 / 92.9k |
| Letta (`letta-code`) | Filesystem Markdown memory: core (always-in-context) + deferred (indexes/files); model-edited tools | Model/operator edits via tools; skills guide writes; no automatic post-turn extractor in code inspected | Core compiled into system prompt; deferred via `MEMORY.md` indexes/tool reads; no vector search in main path | Markdown files, optional git, config limits; not a voice runtime | Apache-2.0 | 2026-12-15 (`letta-code`) / n/a from this check / 25.7k |

---

## Patterns worth borrowing for Bella (ranked)

### 1. Turn-boundary write-behind extraction + pre-LLM retrieval into one replaceable memory block

**What it is:** after the final transcript of a turn, enqueue a background extraction task; before each LLM run, retrieve a small set of relevant memories, compose them as natural prose, and **replace** a single memory message in the context (do not append). Keep the transcript as the faithful record; memory is a derived, editable view.

**Evidence:**
- Pipecat's `Mem0MemoryService` retrieves on `LLMContextFrame` and stores in a background task (`memory.py:177-215`, `:262-296`, `:298-340`). It proves the seam and the off-audio-path write, but its append-without-replacement is the flaw (see above).
- TEN's examples use the same trigger split: retrieve on each final ASR turn, save every N turns or after a 30s idle timer, backgrounded (`EverMemOS extension.py:148-192`, `:316-362`; `PowerMem extension.py:176-248`, `:381-414`).
- mem0's extraction is one LLM call per batch with an additive prompt, dedupe/linking, and a raw-message fallback (`mem0/memory/main.py:881-1040`; `mem0/configs/prompts.py:468+`).

**What to borrow:** the trigger split (per-turn retrieval, interval/idle write, background write), and the idea that extraction should be a separate step with its own prompt and failure fallback. **What not to borrow:** appending a new memory block every turn; visible numbering; 10 items at a low threshold.

**Bella fit:** this is the cleanest match for phase 2 (fact extraction during idle + recall). Bella already has streaming/turn-taking seams; a pre-LLM enrichment step can sit after the final transcript and before the chat call, with a small local extraction path (same chat model or a dedicated small model). Keep the retrieval budget small (e.g., 3-5 short facts, a few hundred tokens) and replace a single block so 8k context does not fill with duplicates. **INFERRED** design; the code evidence is **MEASURED**.

### 2. Core/deferred two-tier memory: tiny always-on profile + larger store, edit/merge, not append

**What it is:** keep a small "core" block that is always in context (stable facts, preferences, working model of the user), and a larger "deferred" store for details that are retrieved only when relevant. Core memory is revised by merging/replacing principles, not grown by appending lines; size caps and indexes keep it legible.

**Evidence:**
- Letta's `maintaining-core-memory/SKILL.md` explicitly frames core memory as "a revision of that prompt, not an append to a log"; edits sharpen, merge, or replace; new principles earn their place; size caps (`maxCoreMemoryCharacters` 65,536, `maxFileCharacters` 20,000) and deferred memory for detail. **MEASURED** (skill text).
- Pipecat's summarizer replaces a range of old messages with one summary message and preserves the system message plus the last 4 messages by default (the example sets 2) (`llm_context_summarizer.py:460-516`). That is the same "compress, don't accumulate" instinct, though it is in-context only.
- mem0's extraction prompt supplies a profile "Summary", "Recently Extracted Memories", and "Existing Memories" specifically to dedupe and avoid re-extracting; the summary is an input to extraction, not an append target (`mem0/configs/prompts.py:468+`).

**What to borrow:** the core/deferred split; "edit, merge, replace" for the profile; a hard token/character budget; a rule that raw transcript does not belong in memory. **What not to borrow:** a summary that silently overwrites facts without a way to correct it; an ever-growing profile.

**Bella fit:** phase 1 (rolling summary of older turns) can be the core block: one prose paragraph or a few bullets-free sentences, replaced each time it is refreshed. Phase 2 (fact extraction + vector recall) is the deferred store: facts live in a local store, and a small profile block is rebuilt/updated from them. The model should never see file paths, IDs, or "memory" mechanics; the block should read as something the assistant knows. **INFERRED**; the discipline is **MEASURED** in Letta/Pipecat/mem0.

### 3. Explicit, user-visible memory commands with inspectable raw transcript files

**What it is:** let the owner say "remember that...", "what do you remember about...", "forget..." and have explicit tools that write/read/rewrite a human-inspectable file (JSONL/JSON), with a spoken confirmation. Explicit commands bypass or supplement automatic extraction, and make the mechanic self-explanatory rather than hidden.

**Evidence:**
- Pipecat's persistent-context OpenAI-Realtime example exposes `save_conversation` (writes the full context to `/tmp/pipecat_conversation_<timestamp>.json`), `get_saved_conversation_filenames`, and `load_conversation` (sets messages and calls `reset_conversation()`). It is explicit, file-backed, and inspectable, though it stores the whole transcript and has no extraction/forgetting. **MEASURED (source)** — `persistent-context-openai-realtime.py:40`, `:53-104`.
- The same example's design is a useful caution: whole-transcript saves are large and contain everything, including sensitive detail; Bella should store facts/events, not necessarily every audio transcript, or redact explicitly. **INFERRED** from the file contents.

**What to borrow:** explicit tools and user-visible confirmation; plain-file storage; a "load into this session" operation that resets the remote/LLM state consistently. **What not to borrow:** saving the entire context by default with no redaction or retention policy.

**Bella fit:** a small "memory ledger" file (one fact/event per line, with timestamp and source turn) plus explicit commands gives the owner auditability and a correction path. It also satisfies "mechanics must be self-explanatory": the assistant can say "I remembered that..." or "I've forgotten that." **INFERRED**; the tool pattern is **MEASURED** in Pipecat.

### 4. Retrieval as an optional tool for deep recall, not the default path

**What it is:** keep the default context small (persona + recent transcript + a compact profile/summary), and give the model an explicit `recall_facts(query)` tool for deep lookup when the question warrants it. The tool returns prose (or a small set of prose lines), not raw IDs/metadata; the model decides whether to call it.

**Evidence:**
- LiveKit's `query_engine.py` exposes `@llm.function_tool query_info` and lets the model call it; the result returns to the model. The `retrieval.py` variant instead injects retrieved docs into the system message every turn — useful, but it is the "always retrieve" option that can bloat context. **MEASURED (source)** — `query_engine.py:31-45`; `retrieval.py:67-79`.
- mem0's diet example uses a tool (`get_food_recommendation`) that calls `memory_client.search(..., limit=5)` and prepends the bullets to the request; the model/tool layer decides when memory is relevant. **MEASURED (source)** — `examples/misc/diet_assistant_voice_cartesia.py:47-58`.
- LiveKit's `speech_only` context helper shows the related hygiene rule: strip tool mechanics/handoffs when passing context to a sub-task, so the model sees words only. **MEASURED (source)** — `examples/hotel_receptionist/context.py:8-18`.

**What to borrow:** the tool-on-demand pattern for rare/deep recall; a prose-only return contract; context hygiene for any tool/subagent handoff. **What not to borrow:** bullet lists and similarity headers; forcing retrieval on every turn (which is what the LiveKit `retrieval.py` variant does for documents).

**Bella fit:** with an 8k model, always-injected top-10 memories plus a summary plus recent transcript is risky. Default to a small profile/summary; use a `recall_facts` tool when the user asks about something specific or the assistant suspects a relevant fact. The tool result should be a few prose sentences the assistant can restate naturally, not a dump. **INFERRED**; the tool/retrieval patterns are **MEASURED**.

---

## Projects to avoid and why

- **0xkaz/realtime-voice-agent-demo for memory:** no memory at all; in-memory transcript only, reset on config change, lost on restart; 2 stars and a single initial commit (2026-06-09). It is still useful for realtime transport/streaming/TTS patterns. **MEASURED** (source/git).
- **Yogesh2072/streaming-voice-agent for memory:** same — in-memory `messages` list, no persistence/extraction/retrieval; 0 stars, tiny. Useful for streaming/chunking/audio-buffer work. **MEASURED** (source/git).
- **TEN examples as a copy-paste memory implementation:** visible bracket tags, bullets, similarity headers, and Chinese/English mixed templates violate Bella's prose-only rule; 5-turn/30s batching is coarse; memU writes a summary as an `assistant` message; PowerMem adds an extra LLM greeting call; EverMemOS's `get_user_profile` is dead code in the example. The trigger architecture is worth borrowing, not the formatting. **MEASURED** (source).
- **Pipecat's `Mem0MemoryService` as-is:** it appends a new memory message every turn without replacing the old one, so context duplicates; it numbers memories and uses a "Based on previous conversations..." prefix; defaults are 10 items/0.1 threshold; the summary is a `user`-role message. The seam is good; the naive insertion is not. **MEASURED** (source).
- **mem0's default cloud path / Qdrant:** fine for a cloud service, but Bella is local; the default vector store is Qdrant and the shipped voice examples use `MEM0_API_KEY`. Bella would need a local backend or a different pluggable store, and should not assume `MemoryClient` works offline. **MEASURED** (config/example); the offline implication is **INFERRED**.
- **LiveKit's LlamaIndex RAG example as personal memory:** it retrieves documents, not facts about the owner; do not mistake document recall for user memory. **MEASURED** (source); the warning is **INFERRED**.
- **Home Assistant Assist expecting memory:** the conversation component has no long-term memory, vector store, or extraction; a `ChatLog` is per-conversation state. If Bella needs memory, do not rely on Assist to provide it. **MEASURED** (source/absence).
- **Letta as a voice framework:** it is an agent harness/CLI with channels, not a realtime voice pipeline; its value is memory discipline, not latency/transport. **MEASURED** (scope); the warning is **INFERRED**.

---

## Open questions for the owner

1. **What is the smallest useful "core" profile?** Name, schedule/routine, communication preferences, aliases, ongoing projects, hard constraints? What should never be in the always-on block (health, finances, location)? This sets the token budget for phases 1 and 2.
2. **Which model should extract facts?** The 8k chat model, a dedicated small extraction model, or the same model in a background task? Extraction quality vs latency vs local load matter; Bella's inference plane is shared with chat/TTS/STT.
3. **When should extraction run?** Every turn, every N turns, on idle, or nightly? TEN's 5-turn/30s is a data point, but Bella's turn length and idle definition are different. Should extraction be skip-able during barge-in/interruption?
4. **How should corrections and forgetting work?** If the owner says "actually I moved" or "forget that", does the extractor update/delete the fact, or append a correction? Who can see the ledger? Is there a spoken confirmation and a file the owner can edit?
5. **What should recall return?** One prose paragraph, 3-5 short sentences, or a tool result the model restates? How many tokens max? How to avoid stale or conflicting facts when the transcript is more recent?
6. **Local vector store choice:** sqlite-vec/FAISS files vs pgvector vs Qdrant. What are the backup, migration, and concurrency implications for a single-user asyncio app? Does Bella need hybrid search (keyword + embedding) for names/entities?
7. **Summary cadence and ownership:** should the rolling summary be regenerated every N turns, on idle, or incrementally (append new facts to a prior summary)? Who summarizes — the same 8k model? What happens when the summary itself approaches the context budget?
8. **How do we keep the model from exposing mechanics?** Even if Bella writes prose, the model may say "according to my memory notes" or repeat labels. Should there be a system-prompt rule, a post-processing filter, or both? What is the acceptable failure mode?
9. **Privacy/retention:** where do fact files live, are they encrypted, how long are transcripts retained, and can the owner export/delete everything? The explicit-command pattern suggests a ledger, but the retention policy is a product decision.
10. **Multi-user/future:** single owner now; if the assistant ever shares a device or room, how should memory be scoped (user_id vs agent_id vs run_id)? Pipecat/mem0/TEN all use IDs, but Bella's single-user assumption may simplify this.

---

## Bottom line (for the next step)

The strongest reusable combination is: **(1)** a pre-LLM enrichment step that retrieves a tiny amount of relevant prose and replaces one memory block, with extraction done in a background task at turn boundaries; **(2)** a core/deferred split where a small always-on profile is edited/merged and a larger local store holds details; **(3)** explicit, inspectable memory commands for corrections and forgetting; and **(4)** an optional recall tool for deep questions. The main thing to avoid is copying any project's visible tags/numbers or its append-every-turn insertion; those are the patterns that most directly violate Bella's prose-only and 8k-budget constraints.
