# Spec: LLM -> TTS streaming (roadmap priority 1)

Status: DRAFT v2 — research landed (see `research/`); sections that cite it
are marked [R1] (realtimetts-streaming-pattern.md) / [R2]
(streaming-cascade-patterns.md). Findings were measured by the researcher
against pinned upstream commits and our own code, not inferred.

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

Five pieces, all additive:

0. **Fix the batch chunker first** [R2 — verified bug]: our
   `split_text_into_chunks` is not number-safe
   (`"The price is 3.5 dollars per unit. That is cheap and fair."`
   -> `['The price is 3. 5 dollars per unit.', ...]`, measured on the
   current code) and has no max-length fallback (a 300-char unpunctuated
   clause is one chunk). R2's recommendation, adopted: add
   number/abbreviation guards (period splits only when followed by
   whitespace; abbreviation shortlist) and a max-length fallback
   (~200-300 chars, cut at the safest boundary scanning backwards) to the
   BATCH function, with regression tests, BEFORE the incremental chunker
   exists. Parity is then against the fixed function — better chunking on
   both paths, not faithful reproduction of the bug.
1. **Streaming chat generation** — `llama_client.generate_stream(...)`: same
   request construction as `generate` (model resolution, system prompt,
   reasoning_effort) but `stream=True`, yielding text deltas as an async
   generator. Skip empty deltas and `content=None` chunks [R2 5.3].
   Thinking-tag handling must be incremental (see Edge cases).
2. **Streaming chat manager variant** — `chat_manager.stream_chat_response(...)`:
   wraps `generate_stream` with the existing prompt construction (history +
   system prompt) so `main.py` can consume an async generator of deltas.
3. **Incremental sentence chunker** — a small class (in `remote_tts.py` or a
   sibling module): `feed(text_delta) -> list[completed chunks]` plus
   `flush() -> final chunk`, implementing the same boundary and merge rules
   as the (fixed) `split_text_into_chunks`. Research-resolved design [R1][R2]:
   - Boundary rule: a terminator `.?!` (or newline) splits only when followed
     by whitespace, end-of-buffer-with-more-coming, or a closing
     quote/bracket (which joins the chunk) — the whitespace rule is what
     keeps `3.5`, `v1.2.3`, `e.g.` intact [R2 1.2].
   - HOLD a trailing delimiter run until known complete (else `...` splits
     differently depending on delta size — measured parity bug [R2 1.3]).
   - Merge short segments to MIN_CHUNK_LENGTH=35 (unchanged), strip segments
     and join with exactly one space (parity fix #2 [R2 1.3]); cap merged
     output at the same max as the batch function.
   - First-chunk strategy: emit as soon as a chunk is complete — no
     extra wait; the 35-char merge is the latency/prosody tradeoff we
     already accept today [R1 first-audio, R2 1.7]. Optional
     force-emit-on-word-count fallback can be a later knob, not v1.
   - Proven achievable: R2 implemented a direct incremental version of the
     algorithm and matched batch output on 9/9 cases with exactly the two
     fixes above.
4. **Streaming consumer in `main.py`** — behind a
   `BELLA_STREAM_CHAT` env flag (default ON, reversible via config, see
   Reversibility): iterate deltas -> feed chunker -> for each completed
   chunk: `clean_response_for_tts(chunk)` then
   `tts_engine.generate_speech(chunk, stream=True)`; accumulate the full
   response for history; on stream end, flush the chunker; then
   `wait_until_done()` as today. The non-streaming path stays as the
   fallback and for flag-off runs.
   - Synthesis stays strictly sequential per chunk (Bella's current shape):
     this is implicit backpressure — the LLM cannot run far ahead of TTS
     [R2 3.3 recommends this as the sane default; R1 measured that
     RealtimeTTS's own watermark backpressure is broken and does nothing].
   - The consumer loop checks `tts_engine.is_stopped` between chunks (see
     the cancellation seam below).

### Trace additions

- `chat.first_token` timed event (end-of-speech -> first delta) — the new
  headline metric.
- `chat.chunk` events as each chunk is handed to TTS (so the panel shows
  generation and synthesis overlapping).
- Existing `tts.chunk` events unchanged; R2 additionally recommends (plan
  can adopt selectively): a `stream.complete` marker and chunk index on
  events, so a truncated reply is visible as such.

## Interaction with turn-taking (roadmap Priority 3)

Streaming changes the substrate barge-in plugs into: today generation is
FINISHED before playback, so `tts_engine.stop()` alone is a complete
interrupt. After streaming, generation and playback overlap, and research
[R1 cancellation, R2 §2] shows the failure mode to avoid: RealtimeTTS's
`stop()` leaves the LLM producer running — wasted tokens, growing queue,
tail audio after the interrupt. We therefore build the seam now, but no
barge-in behavior:

1. **One cancellable turn task**: the streaming consumer runs as an
   `asyncio.Task`. A future interrupt = cancel that task + `tts.stop()` +
   closing the LLM HTTP stream (all four resources of R2 §2.1: LLM stream,
   TTS request, playback buffer, conversation state). v1 implements the
   task seam + cooperative checks; the interrupt *caller* arrives with
   stage 1.
2. **Epoch/turn-id discipline** [R2 §2.4]: a stale turn's late chunks are
   discarded at the source, so a cancelled turn cannot speak after a new
   one starts (double-speak is a listed failure mode).
3. **Interrupt = discard, never flush** [R2 §1.5]: on cancellation the
   chunker's pending buffer is dropped, not spoken. Normal end flushes;
   cancel discards — an asymmetry chosen deliberately (upstream does the
   same).
4. **Partial-response history policy**: when barge-in lands, history
   should record what was actually spoken (append once, in a `finally`,
   marked partial [R2 §2.3-2.4]). v1 keeps today's semantics (full
   response plays, raw text stored); the consumer appends the accumulated
   text in its `finally` so the seam exists.
5. **`stop()` is a request, not a barrier** [R2 §2.3]: callers that need
   a synchronous stop must await the turn task (with timeout). Design
   the loop so the next turn cannot start while the old task is live.
6. **Chunk granularity is interrupt cost**: finer chunks = faster first
   audio AND less synthesized-but-unheard audio discarded on barge-in;
   the 35-char merge already lands in a good place.
7. **Decoupled from recorder state**: the streaming consumer must not
   assume the recorder is paused while it consumes — turn-taking stage 1
   un-pauses the recorder during playback, and the consumer must behave
   identically either way (see tasks/turn-taking/approach-assessment.md).
8. **Epoch/turn-id is loop-level state**: owned by the interaction loop,
   shared with any future interrupt source — not private to the streaming
   consumer.
9. **Interrupts apply from generation start, not just playback start**
   [added after Jev confirmation]: streaming creates a silent window the
   old loop never had — the user may barge in while the chat stream runs
   and no audio has played. Cancellation must work pre-first-audio: cancel
   the stream, no TTS to stop, no start marker emitted [R2 §5.4 "stop
   before first audio"]. The interrupt source (Jev rolling-window VAD)
   polls from turn start to turn end, not only during playback.
10. **Flag matrix** [added]: `BELLA_STREAM_CHAT` x `BELLA_BARGE_IN` —
    ON/ON: full cancellation path (seams 1-5 exercised live);
    ON/OFF: seams exist but no interrupt source (this feature's default);
    OFF/ON: barge-in against non-streaming playback — generation is
    already complete when Bella speaks, so `tts.stop()` alone is a
    complete interrupt, no stream to close;
    OFF/OFF: today's loop. Tests must cover all four.
11. **Cancellation timeout is budgeted, not guessed** [added]: measured
    Jev decision worst-case under TTS load is 60 ms and TTS stop is a
    queue drain, so awaiting the cancelled turn task with a 500 ms
    ceiling is generous; exceeding it means something is genuinely stuck
    (log it, force cleanup per R2 §2.4).

Post-Jev note for verification: the contention measurement so far covers
cls during TTS synthesis only. Once streaming lands, re-measure cls
latency with chat streaming + TTS + VAD live concurrently (expected fine:
quartet co-residency 10350 <= 15500 with huge latency headroom).

Trace zero-point note: `chat.first_token` measures from turn commit —
today the silence timer, from stage 2 the Jev EOU decision. The trace
event must record which source committed the turn when EOU lands.

Explicitly out of scope for this feature: VAD during playback, any
endpointing change, echo gating — only the seams above.

## Edge cases

- Thinking models: reasoning tokens must never reach the chunker/TTS —
  the incremental think-strip sits UPSTREAM of the chunker [R2 5.1];
  a chunk boundary inside a thinking block must never be spoken.
- Asterisk-pair spanning a chunk boundary in `clean_response_for_tts`
  (stateless regex per chunk) — accept minor residual asterisks in v1
  (rare in practice, harmless to TTS); revisit only if observed live.
- Stream/endpoint error mid-generation: speak what already arrived,
  record the accumulated text in history, mark the turn incomplete in
  the trace (`stream.complete=false` [R2 §1.5]); no worse than today's
  error path.
- Empty stream: behave like today's empty-response branch; never send an
  empty TTS request.
- Missing end sentinel: the consumer must always terminate on normal end,
  error, or cancel (task cancellation + `finally`), never hang waiting
  for deltas [R2 §5.3].
- Interrupt (`tts_engine.stop()`): consumer stops consuming between
  chunks and the LLM HTTP stream is closed (see turn-taking seam).
- History must contain the FULL accumulated response text, raw —
  unchanged from today (decision recorded; revisit with barge-in).

## Reversibility

- `BELLA_STREAM_CHAT` env flag, default ON for this feature branch, flipped
  back to OFF = byte-for-byte today's loop. Reverting is a config change,
  not a code change (same containment philosophy as roadmap Priority 3's
  `BELLA_BARGE_IN`).
- Implementation follows the existing convention: a `stream_chat()` accessor
  in `Bella/src/inference/config.py` beside `chat_effort()` (dotenv-loaded,
  truthy check), documented in the module's env-var docstring.
- Non-streaming code paths remain intact and exercised by tests.
- The batch chunker fix (piece 0) intentionally ships inside the flag-on
  world too: it corrects number-safety on both paths and its regression
  tests are flag-independent. Flag OFF then differs from today's main only
  by the fixed chunking (a strict improvement, not a behavior risk).

## Acceptance criteria

- [ ] Trace panel shows `tts.chunk` events DURING chat generation for long
      answers (overlapping timeline), not only after it.
- [ ] First audio for a long answer (>5 sentences) plays measurably sooner
      than the non-streaming path; log the sequential-sum vs measured
      comparison (R2 §4.4 attribution pattern) on the trace panel.
- [ ] Flag OFF produces the current loop behavior, except the batch
      chunker number-safety fix which applies to both paths.
- [ ] Chunk boundaries of streamed vs. non-streamed rendering of the same
      text are identical (chunker parity, incl. the fixed batch rules).
- [ ] Number-safety regression: `3.5`, `v1.2.3`, `e.g.`, `Dr.`, ellipsis
      runs, and a long unpunctuated clause all chunk correctly on BOTH
      paths (tests exist and pass; today's batch path FAILS the decimal
      case — measured).
- [ ] All existing tests pass; new tests cover the incremental chunker
      (incl. delta-size independence), the streaming consumer, flag
      off/on, thinking-tag exclusion, and clean cancellation (no hang,
      no double-speak, pending discarded not flushed).
- [ ] No interaction-semantics change: recorder pause/resume behavior,
      `wait_until_done` placement unchanged.

## Open questions (resolved by research; remaining for plan)

Resolved: first-chunk strategy (emit-on-complete, no extra wait),
backpressure (sequential per-chunk synthesis kept as the implicit bound;
audio queue already drained by `stop()`), max-length fallback (add to both
batch and incremental, ~200-300 chars, backward cut scan), boundary rules
(whitespace-guarded terminator + HOLD on delimiter runs + closing
quotes/brackets kept with their chunk).

Remaining for the plan:
- Exact abbreviation shortlist v1 (R2 proposes a starting set: Dr, Mr, Ms,
  Prof, etc, e.g, i.e, vs, St, Fig, No, Inc, Ltd, U.S).
- Whether to add `stream.complete` and chunk-index trace fields in v1.
- Whether history stores raw (current) — decision recorded as raw, v1.
