# Streaming — implementation notes

Log of deviations and essential findings, appended by the agent as work
progresses. Entries come in exactly two kinds:

- **Task entries** (`### PHnTSKm — name`): filed under an *existing*
  task of the current phase — precise findings for that task.
- **Phase-level entries** (`### PHn (phase-level, forward-looking)`):
  filed when a task completes and the finding concerns a *future* phase
  whose tasks do not exist yet. When the next phase is tasked, its writer
  must read and incorporate these entries first.

The agent executing a task reads: entries for THAT task, plus
phase-level entries of its own phase and every earlier phase.

---

## PH1 — Batch chunker fix

### PH1TSK1 — number-safety guards

- Rewritten as a boundary scanner (`_BOUNDARY_RE` +
  `_is_sentence_end`): whitespace-guarded terminator rule, closing
  quotes/brackets join, abbreviation guard via module constant
  `ABBREVIATIONS` + token regex `([\w.]+)\s*$`. Merge loop untouched.
- Deliberate deviation: newline runs always split (R2 §1.3's rule),
  not subject to the whitespace check.
- For PH1TSK2: the backward boundary scan must cut at a position that
  `_is_sentence_end` would accept, and the abbreviation guard's token
  regex must not be confused by a cut in the middle of a token.
- For PH3 (parity): reuse `ABBREVIATIONS` and `_TOKEN_BEFORE_RE`
  exactly; token extraction is case-insensitive on the match.

### PH1TSK2 — max-length fallback

- Cap = `MAX_CHUNK_LENGTH = 250`; `_cut_position` (backward scan,
  PH1TSK1 guards reused) + `_split_overlong` (hard split + debug log).
- Cap applies to the merged buffer too: an overshoot flushes the
  buffer (always < min_length there) before cutting the lone segment.

### PH1 (phase-level, forward-looking)

- **PH3 parity requirement — cap semantics**: cap-cut pieces are
  emitted IMMEDIATELY, bypassing the 35-char merge; only a remainder
  below min_length stays pending. The incremental chunker must do the
  same or parity tests will diverge on run-on inputs.
- **PH3 must reuse, not restate**: `_is_sentence_end`, `_cut_position`,
  `_split_overlong`, `ABBREVIATIONS`, `_TOKEN_BEFORE_RE` are shared
  predicates — the incremental chunker should call them so parity is
  structural. Note: in batch, segments never contain accepted
  terminators (they end at them) — the incremental chunker feeding
  arbitrary deltas WILL hit that branch of `_cut_position`; keep it.
- Batch segment invariant (PH1TSK1): raw segments are stripped, so
  they contain no newlines and no accepted terminator runs; tests can
  rely on this.

## PH2 — Streaming chat layer

### PH2TSK1 — mock chat completions route

- `CHAT_RESPONSE_TEXT` (module constant, monkeypatch-overridable) is
  the response body for BOTH wire formats on the mock; 4-char deltas.
- The mock sends the whole SSE payload with Content-Length at once —
  tests must not depend on socket-level arrival timing.

### PH2TSK2 — generate_stream + think-strip

- `ThinkStripFilter` divergence from the batch regex (recorded per
  directive 4): an UNCLOSED think block at stream end is swallowed by
  the incremental filter, while `generate()`'s batch regex leaves an
  unclosed block visible. PH4/PH5: if a live model emits unterminated
  think blocks, the two paths will differ — decide then.
- `generate_stream` closes both the SDK stream AND the per-call
  `AsyncOpenAI` client in `finally` — any future streaming caller must
  not create long-lived clients behind this function's back.
- The mock's chat routes send `Connection: close`; keep-alive would
  hang `MockEndpoint.stop()` (single-threaded handler loop waits on
  the open connection). If a future mock route serves the OpenAI
  client, add the same header.
- `pyproject.toml` pythonpath now includes `Bella/tests/inference`
  (for importing `mock_endpoint` from other test dirs).

### PH2TSK3 — stream_chat_response

- `CHAT_REQUESTS` on the mock records every chat completion body
  (newest last) — future consumer tests can assert prompt/model the
  same way.

### PH2 (phase-level, forward-looking)

- PH4 entry point: `stream_chat_response(user_input, history_context,
  model=None, timeout=20.0)` from `src.llm.chat_manager` — an async
  generator of clean deltas that RAISES on failure (never error
  strings). The consumer must: catch, speak-what-arrived, append
  accumulated text to history in a `finally`, and rely on task
  cancellation to close the HTTP stream (the generator's `finally`
  already closes stream + client).
- Stream timeout (60 s default in `generate_stream`, 20 s via the
  wrapper) wraps the WHOLE stream, including the consumer's
  processing time between yields — same semantics as today's
  full-response wait. If PH4 wants per-delta idle timeouts instead,
  that is a change to `generate_stream`, decide then.

## PH3 — Incremental sentence chunker

### PH3TSK1 — StreamingSentenceChunker

- API: `feed(delta) -> List[str]` (chunks that became final), `flush()
  -> List[str]` (remaining chunks — may be several on a cap-cut tail;
  deliberate deviation from the plan's `str|None`), `feed` after
  `flush` raises `RuntimeError`. Chunker constructor takes
  `min_length` (default `MIN_CHUNK_LENGTH`).
- Internal shape for PH4: one chunker instance PER TURN (it is
  stateful); create at stream start, `feed` every delta, `flush` on
  normal end. On cancellation: drop the instance — pending buffer is
  discarded by construction (spec seam 3, discard-never-flush).

### PH3 (phase-level, forward-looking)

- Parity is now structural: `_extract_segments` and `_merge_step` are
  the shared implementation of both paths. PH4 must NOT chunk outside
  the chunker (e.g. no ad-hoc sentence splitting in main.py) — any
  future boundary-rule change lands in the predicates and both paths
  follow.
- The batch function `split_text_into_chunks` was refactored into the
  shared helpers; its observable behavior is unchanged (existing tests
  untouched). Any future edit to chunking rules must keep
  `test_chunker_parity_with_batch` green.

## PH4 — Streaming consumer + turn-taking seams

### PH4TSK1 — stream_chat() accessor

- `stream_chat()` default ON; falsy set is ("0", "false", "off", "no")
  case-insensitive. The docstring env-var list now also covers
  BELLA_CHAT_EFFORT (was missing).

### PH4TSK2 — streaming turn consumer

- `speak_streaming_response` is module-level in `main.py`; emits
  `chat.first_token` (first delta), `state=SPEAKING` (first chunk
  handed to TTS — the LOOP must not emit SPEAKING on the streaming
  branch), `chat.chunk` (index, 80-char preview), `stream.complete`.
- History append lives in the helper's `finally` (user + raw text,
  once) — the LOOP must not append on the streaming branch.
- Cancellation-test shape: a delta whose only boundary sits at its
  END emits nothing (HOLD rule); slow generators must yield
  `"sentence. "` (trailing space) so a chunk is spoken mid-stream
  before the forever-wait.
- Test tracer capture: monkeypatch the singleton's `path`/`enabled`
  (`main_module.tracer`), not the env (import-time read).

### PH4TSK3 — loop integration + cancel ceiling

- The streaming branch ends in `continue` ahead of the byte-identical
  non-streaming block; the flag-OFF path is the old code exactly.
- `chat.first_token` zero-point = fresh `turn_committed` at the
  THINKING point (NOT the loop-top listening-start `turn_started`) —
  the spec's "turn commit" reading; PH5 must interpret first_token
  accordingly.

### PH4 (phase-level, forward-looking)

- For PH5 (live verification): run with `--panel`; long answers must
  show `chat.chunk` + `tts.chunk` DURING generation; measure first
  audio streaming vs `BELLA_STREAM_CHAT=0` on the same prompts
  (sequential-sum vs measured, R2 §4.4); walk the spec acceptance
  checklist; update `.env` example / README flag docs; re-measure Jev
  cls latency with chat streaming + TTS live concurrently.
- For turn-taking stage 1 (future feature): the interrupt caller
  needs `turn_epoch += 1` + `tts_engine.stop()` +
  `await cancel_turn_task(turn_task)` — everything else (HTTP stream
  close, pending discard, history append) is already inside
  `generate_stream` / `speak_streaming_response`. The loop exposes
  `turn_task` at function scope for exactly this.
- `cancel_turn_task` swallows CancelledError belonging to the awaited
  task; if the CALLER itself gets cancelled mid-`cancel_turn_task`
  that cancellation is absorbed — acceptable for loop-shutdown use;
  revisit if the future interrupt caller runs in a cancellable task.

## PH5 — Live verification & acceptance

### DEFECT (found live in PH5TSK2, fixed 2026-12-15, PH1 scope reopened)

- **Abbreviation guard was dead for capitalized abbreviations**: the
  membership test lowercased the token but not the tuple — `"mr" in
  ("Dr", "Mr", ...)` is False. Only lowercase entries (e.g, etc, vs)
  ever worked. Masked in all tests and probes by the 35-char merge,
  which absorbs wrong abbreviation splits into identical-looking
  output — output-level assertions cannot see this class of bug.
  Fix: `_ABBREVIATIONS_LOWER` frozenset, membership case-insensitive
  in both directions.
- **Period glued to a paragraph break did not split**: the run
  `.\n\n` starts with a period, so the period's whitespace rule
  applied and rejected it — newlines swallowed, segment ran past the
  paragraph, next boundary split after "Mr." (bare "Mr." chunks
  live). Fix: any `\n` inside a terminator run is a deliberate break
  → always accepts.
- Regression tests added at the SEGMENT level (merge-proof):
  `_extract_segments` assertions, case variants (Dr/DR/dr/Mr/MR/Fig/
  No), the paragraph shape, a no-stranded-"Mr." chunk invariant, and
  the live shape in the parity corpus (batch == incremental).
- Lesson recorded: boundary-behavior changes must be tested at the
  segment level; merged chunk output hides them.

### PH5TSK3 — Jev contention re-measure + acceptance walk

- **Jev cls under quartet load: median 28 ms, p95 36 ms, MAX 52 ms**
  (n=2902 probes during 3 rounds of concurrent streaming chat + TTS
  synthesis) vs warm baseline 14 ms. P(true) 0.965 throughout. Cold
  2393 ms = one-time model load (Jev stays resident in stage 1).
  Comfortably inside the 160 ms decision window and the 500 ms cancel
  ceiling; no eviction spikes — quartet co-residency confirmed live.
- Probe payloads: the plane's TTS is voice-clone based — the voice is
  `clara` (from .env), and `response_format`/`stream_format` are
  mutually exclusive (both keys together -> 500).
- **Spec acceptance: ALL criteria PASS** (walk in the task's final
  brief; criterion 5 after the live Mr.-chunk defect, fixed db3dd39;
  the ON/ON barge-in cell is N/A until turn-taking stage 1).
  Feature verdict: ACCEPTED.

### PH5TSK1 — flag docs + live smoke

- Docs shipped: `.env.example` + README table row for
  `BELLA_STREAM_CHAT`.
- Live: `-m live` green; boot smoke reached LISTENING; warm timings:
  chat 258 ms, STT 1570 ms, TTS 10577 ms cold (TTS TTFT 107 ms warm).
- REAL streaming turns already captured in the smoke trace
  (/tmp/bella-smoke-trace.jsonl): first_token 40/30/44 ms; three
  turns, all `stream.complete complete=true`. The pipeline works live.

### PH5TSK2 — live voice verification

- **First audio measured (same prompt, ON vs OFF): 0.85 s vs 4.88 s
  (5.7x faster streaming)**; overlap 31/32 tts chunks during
  generation ON, 0/21 OFF. Sequential-sum attribution matches measured
  on both paths (R2 §4.4).
- **Trace-reading rule for PH5TSK3 and the panel**: a `tts.chunk`
  event's timestamp is the chunk's synthesis COMPLETION, not first
  audio; first audio = event t − chunk synth ms + ttft ms. Reading
  event times as first audio overstates latency by the chunk
  synthesis duration (measured: +8.44 s event vs +0.85 s actual audio).
- Model variance between runs (58 s vs 4.5 s generation) is persona
  randomness, not a pipeline variable; the overlap ratio is the
  robust comparison metric.
- Operational: llama-swap evicted Bella's whole quartet when a
  35B claimed the GPU mid-test (ai-artist Hermes routine) — warmups
  queue behind the swap, appearing as a hang. Check
  `llama-swap.log` eviction lines + nvidia-smi before debugging Bella.
