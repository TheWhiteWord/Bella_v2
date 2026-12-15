# Spec: LLM -> TTS streaming (roadmap priority 1)

Status: DRAFT (research tasks in flight; sections marked [research] will be
refined from `research/realtimetts-streaming-pattern.md` and
`research/streaming-cascade-patterns.md` when they land)

## Problem

Bella waits for the **full** chat response before speaking. For long answers
the user hears silence for the entire generation time, even though the TTS
engine already supports per-chunk streamed synthesis. Waiting for the last
token is the last avoidable latency in the pipeline (roadmap:
`Bella/docs/interaction_roadmap.md`, Priority 1).

## Goal

Stream chat tokens from the inference endpoint, split them into sentence
chunks as they arrive, and feed each completed chunk to the TTS engine
immediately, so first audio plays after roughly the first sentence instead of
after the full response.

Non-goals (unchanged):
- No interaction-semantics change: recorder still paused while Bella speaks;
  no barge-in, no turn-taking changes.
- The TTS engine, playback queue and sentence-boundary rules keep their
  current behavior.
- We reimplement the sentence-buffer pattern against our own `remote_tts`;
  we do NOT adopt the RealtimeTTS library.

## Current behavior (verified against code)

Pipeline today (`Bella/main.py` main_interaction_loop):
1. `generate_chat_response` (`Bella/src/llm/chat_manager.py`) -> `generate`
   (`Bella/src/llm/llama_client.py`) — a **non-streaming**
   `client.chat.completions.create(...)`, full text returned at once.
   Thinking tags `...</think...>` are stripped post-hoc; `reasoning_effort`
   is already configurable.
2. `clean_response_for_tts` (`Bella/src/utility/response_cleaner.py`) —
   stateless regex cleanup (asterisks, markdown, backticks).
3. `tts_engine.generate_speech(cleaned, stream=True)`
   (`Bella/src/inference/remote_tts.py`) — splits the WHOLE text via
   `split_text_into_chunks` (sentence boundaries `[.!?\n]+`, merge to
   `MIN_CHUNK_LENGTH = 35`), then synthesizes chunks sequentially, SSE
   audio deltas streamed to a playback queue feeding a persistent `pacat`
   process. `tts.chunk` events already carry text + TTFT per chunk.
4. `wait_until_done()` before recording resumes.

Trace panel (`Bella/src/ui/trace_panel.py`) renders `tracer` events
(`Bella/src/utility/tracer.py`) as a timeline — the feature is debuggable
by construction.

Tests: `Bella/tests/inference/test_remote_tts.py` (14 tests incl. chunker
tests), mock endpoint at `Bella/tests/inference/mock_endpoint.py`,
pytest-asyncio strict mode, `-m live` deselected by default.

## Proposed design

Four pieces, all additive:

1. **Streaming chat generation** — `llama_client.generate_stream(...)`: same
   request construction as `generate` (model resolution, system prompt,
   reasoning_effort) but `stream=True`, yielding text deltas as an async
   generator. Thinking-tag handling must be incremental (see Edge cases).
2. **Streaming chat manager variant** — `chat_manager.stream_chat_response(...)`:
   wraps `generate_stream` with the existing prompt construction (history +
   system prompt) so `main.py` can consume an async generator of deltas.
3. **Incremental sentence chunker** — a small class (in `remote_tts.py` or a
   sibling module): `feed(text_delta) -> list[completed chunks]` plus
   `flush() -> final chunk`, implementing the same boundary and merge rules
   as `split_text_into_chunks` (so streamed and non-streamed output chunk
   identically). [research] Exact first-chunk strategy (flush first short
   sentence immediately vs. wait for min-length merge) and max-length
   fallback so audio never starves on long unpunctuated text.
4. **Streaming consumer in `main.py`** — behind a
   `BELLA_STREAM_CHAT` env flag (default ON, reversible via config, see
   Reversibility): iterate deltas -> feed chunker -> for each completed
   chunk: `clean_response_for_tts(chunk)` then
   `tts_engine.generate_speech(chunk, stream=True)`; accumulate the full
   response for history; on stream end, flush the chunker; then
   `wait_until_done()` as today. The non-streaming path stays as the
   fallback and for flag-off runs.

### Trace additions

- `chat.first_token` timed event (end-of-speech -> first delta) — the new
  headline metric.
- `chat.chunk` events as each chunk is handed to TTS (so the panel shows
  generation and synthesis overlapping).
- Existing `tts.chunk` events unchanged.

## Edge cases

- Thinking models: reasoning tokens must never reach the chunker/TTS.
  Incremental equivalent of the current `think`-strip. [research] confirm
  what upstream recommends for streamed reasoning.
- Asterisk-pair spanning a chunk boundary in `clean_response_for_tts`
  (stateless regex per chunk) — accept minor residual asterisks or buffer;
  decide in plan.
- Stream/endpoint error mid-generation: speak what already arrived, record
  the full accumulated text in history; no worse than today's error path.
- Empty stream: behave like today's empty-response branch.
- Interrupt (`tts_engine.stop()`): stop consuming deltas — loop already has
  `is_stopped` semantics on the TTS side; consumer must check it.
- History must contain the FULL response text (cleaned or raw — decide in
  plan; today raw `response` is stored).

## Reversibility

- `BELLA_STREAM_CHAT` env flag, default ON for this feature branch, flipped
  back to OFF = byte-for-byte today's loop. Reverting is a config change,
  not a code change (same containment philosophy as roadmap Priority 3's
  `BELLA_BARGE_IN`).
- Non-streaming code paths remain intact and exercised by tests.

## Acceptance criteria

- [ ] Trace panel shows `tts.chunk` events DURING chat generation for long
      answers (overlapping timeline), not only after it.
- [ ] First audio for a long answer (>5 sentences) plays measurably sooner
      than the non-streaming path (compare `chat.first_token` + first
      `tts.chunk` vs. full `chat` duration; quantify on the trace panel).
- [ ] Flag OFF produces behavior byte-identical to today.
- [ ] Chunk boundaries of streamed vs. non-streamed rendering of the same
      text are identical (chunker parity).
- [ ] All existing tests pass; new tests cover the incremental chunker, the
      streaming consumer, flag off/on, and the thinking-tag edge case.
- [ ] No interaction-semantics change: recorder pause/resume behavior,
      `wait_until_done` placement unchanged.

## Open questions (to resolve in plan)

- [research] First-chunk strategy and max-length fallback thresholds.
- [research] Backpressure policy if TTS synthesis is slower than token
      generation (queue-bound? block the generator? — today synthesis is
      sequential per chunk and fast).
- Whether history stores raw or cleaned response text (current: raw).
