# PH4TSK2 — Streaming turn consumer (`speak_streaming_response`)

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. PH2 delivers
clean text deltas (`stream_chat_response`), PH3 the incremental
chunker (`StreamingSentenceChunker`). This task builds the consumer
that joins them: iterate deltas, chunk, clean, hand each chunk to
TTS, accumulate raw text, and append history once in a `finally`. It
is a helper in `main.py` taking an async iterable of deltas — pure
orchestration over injectable inputs, so it is fully testable without
audio hardware or HTTP. The loop wiring is PH4TSK3.

**Read first:**
- `tasks/streaming/plan.md` — PH4, all practice sections.
- `tasks/streaming/phases/PH4-streaming-consumer.md` — this phase's
  fixed design shape (epoch closure, lazy SPEAKING, history-in-finally).
- `tasks/streaming/phases/NOTES.md` — ALL phase-level entries (PH2's
  entry-point contract and PH3's chunker lifecycle are binding), plus
  PH3TSK1's task entry.
- `tasks/streaming/spec.md` — design piece 4, seams 1-11, "Edge cases".
- `tasks/streaming/research/streaming-cascade-patterns.md` — §2
  (cancellation: the four resources, epoch discipline,
  discard-never-flush, stop-is-a-request), §5.3/5.4.
- `Bella/main.py` — the interaction loop (where the helper will be
  wired in PH4TSK3); the existing `tracer` usage patterns.
- `Bella/src/inference/remote_tts.py` — `generate_speech` /
  `is_stopped` / `stop` semantics. TRAP (verified live):
  `generate_speech` RESETS `is_stopped = False` at its start — read
  the flag BEFORE handing over each chunk, never after.
- `Bella/src/utility/response_cleaner.py` — `clean_response_for_tts`
  (stateless per-chunk cleanup; the spec accepts residual asterisks
  when a pair spans chunks — do not add state to the cleaner).
- `Bella/tests/inference/test_tracer.py` — how tracer output is
  captured in tests (if it covers the JSONL-capture pattern; otherwise
  capture via `BELLA_TRACE_FILE` monkeypatched to a tmp path).

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/main.py` — add the
  helper (module level, after the existing helpers, before
  `main_interaction_loop`). No loop changes in this task.
- New test file `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/test_streaming_turn.py`
  (beside the other integration-level tests; the fake-TTS and
  delta-generator harnesses live here).

## Design (fixed — implement as specified)

    async def speak_streaming_response(
        tts_engine, deltas, *, turn_started, history, user_input,
        is_active, model_id=None,
    ) -> Tuple[str, bool]

- `deltas`: async iterable of clean text deltas (from
  `stream_chat_response` in the loop; custom generators in tests).
- `turn_started`: `time.perf_counter()` value at turn commit — the
  zero-point for `chat.first_token` (the trace event must record what
  committed the turn is NOT yet possible — today it is always the
  silence timer; the zero-point field is passed, not derived).
- `history`, `user_input`: the consumer appends BOTH exactly once, in
  its `finally` (seam 4): user first, then the accumulated raw text —
  today's ordering. v1 stores raw accumulated text (spec decision);
  the partial marker is the `stream.complete` trace event, never
  history content.
- `is_active`: closure over the loop-level epoch (seams 2/8); checked
  between chunks together with `tts_engine.is_stopped`.
- Returns `(accumulated_text, completed)`.

Consumer loop:
1. First delta: `tracer.timed("chat.first_token", turn_started)`.
2. Accumulate every delta into the raw response.
3. `chunks = chunker.feed(delta)`; for each chunk, in order:
   - If `not is_active()` or `tts_engine.is_stopped`: STOP consuming
     (break out; discard pending — never flush; return
     `(accumulated, False)`).
   - `state=SPEAKING` trace event emitted LAZILY here, on the FIRST
     chunk handed to TTS of this turn (seam 9: a turn cancelled
     pre-first-audio never marks SPEAKING).
   - `cleaned = clean_response_for_tts(chunk)`; if `cleaned` is empty
     or whitespace-only, skip it (never send an empty TTS request) —
     but the raw chunk still counts as spoken for accumulation.
   - `await tts_engine.generate_speech(cleaned, stream=True)` —
     strictly sequential per chunk: implicit backpressure (spec).
   - `tracer.event("chat.chunk", index=<running index>, text=<chunk
     preview, first 80 chars>)`.
4. Normal stream end (the async-for completes): speak the chunker's
   `flush()` remainder through the same per-chunk pipeline (flush
   returns a LIST — PH3 NOTES), then `completed = True`.
5. Errors from `deltas` mid-stream: catch `Exception` (NOT
   CancelledError — it is BaseException, must propagate), speak
   nothing extra (what arrived is already spoken), `completed = False`.
   Do not re-raise: the caller (loop) treats incomplete like today's
   error path.
6. `finally`: append `user_input` + accumulated raw text to `history`
   (exactly once), emit `tracer.event("stream.complete",
   complete=<completed>)`. On cancellation (CancelledError propagating
   through): pending is discarded by never flushing, history still
   appends, `stream.complete` carries `complete=False`.
- Empty stream (zero deltas): no TTS request, no chunker flush
  content; return `("", True)`; the SPEAKING state is never emitted.
- One `StreamingSentenceChunker` instance per call (per turn) —
  created at the top, dropped on exit (seam 3 by construction).

## Directives

1. Perform ONLY this task, after PH4TSK1 is complete.
2. Implement the helper per the fixed design. Keep it orchestration
   only: no chunking logic of its own (PH3 NOTES: no chunking outside
   the chunker), no prompt construction (PH2 owns it), no direct HTTP.
3. Test harness in the new test file:
   - `FakeTTS`: records `(text)` per `generate_speech` call, exposes
     `is_stopped` (settable by the test), no-op `wait_until_done`.
   - Delta generators: plain `async def` generators the tests control
     (immediate, multi-chunk, erroring mid-way, slow-forever for
     cancellation, empty).
   - Tracer capture: monkeypatch `BELLA_TRACE_FILE` to a tmp path
     (and `BELLA_TRACE` on), parse the JSONL in assertions.
4. Tests (async, `@pytest.mark.asyncio`):
   - Assembly: multi-sentence delta stream -> chunks spoken in order,
     full text == concatenated deltas, completed=True.
   - First-token trace: `chat.first_token` present with the expected
     zero-point semantics; `chat.chunk` events carry ascending
     indexes; `stream.complete` complete=True on normal end.
   - Lazy SPEAKING: `state=SPEAKING` appears only after the first
     chunk is spoken; an empty stream emits no SPEAKING.
   - Cleaning: chunks pass through `clean_response_for_tts` (feed a
     chunk with asterisks/markdown and assert the TTS saw it cleaned);
     a chunk that cleans to empty is skipped, no empty TTS request.
   - Empty stream: no TTS call, `("", True)`, history appended.
   - Mid-stream error: deltas raise after some chunks were spoken ->
     the already-spoken chunks remain, completed=False, history
     appended once with the partial accumulated text, no raise.
   - `is_stopped` between chunks: set `is_stopped=True` on the fake
     after the first chunk -> consumption stops, remaining chunks NOT
     spoken, completed=False, history appended once.
   - `is_active` False: same shape as is_stopped (epoch discipline).
   - Cancellation: `asyncio.create_task(speak_streaming_response(...))`
     on a slow-forever delta generator, cancel, await with a generous
     timeout: no hang, no flush spoken (pending discarded),
     completed never True, history appended exactly ONCE (assert the
     list length), CancelledError propagates.
   - History-in-finally: assert exactly one user+assistant pair even
     on the error and cancel paths (no duplicate appends).
5. Full suite green: `uv run pytest`.

## Checklist (for the performer)

- [ ] NOTES.md read (all phase-level entries; PH2/PH3 contracts binding)
- [ ] Helper implemented per the fixed design (signature, finally-once history,
      lazy SPEAKING, is_stopped-before-handover, discard-not-flush)
- [ ] `chat.first_token` / `chat.chunk` / `stream.complete` trace events emitted
- [ ] Fake harness + the full test battery above
- [ ] No loop changes (PH4TSK3 owns wiring)
- [ ] Full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` (this task if precise,
      otherwise a phase-level entry for PH4TSK3 / PH5)

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- `speak_streaming_response` in `main.py` exactly per the fixed design:
  injectable deltas, lazy SPEAKING on first chunk handed to TTS,
  `chat.first_token` on first delta, `chat.chunk` with running index +
  80-char preview, `stream.complete` with the completed flag, history
  (user + raw accumulated) appended exactly once in `finally`,
  `is_stopped`/`is_active` checked before every handover, mid-stream
  `Exception` caught (speak-what-arrived, completed=False, no raise),
  CancelledError propagates (pending discarded by never flushing).
- A chunk that cleans to empty is skipped but the raw text still
  accumulates (raw history preserved) — tested with an
  asterisk-wrapped chunk.
- Two test-expectation bugs found in my own first draft (not
  implementation bugs): `chat.first_token` precedes `state=SPEAKING`
  (first delta vs first chunk — correct semantics), and a cancel test
  hung because a delta whose only sentence boundary sits at its END
  emits nothing (the HOLD rule) — the slow generator now yields
  `"sentence. "` with a trailing space so the boundary is accepted
  mid-pending. Recorded here because PH4TSK3's cancellation tests must
  use the same shape.
- Tests: 9 (assembly vs `split_text_into_chunks`, trace events, lazy
  SPEAKING, cleaning + empty-clean skip, mid-stream error, is_stopped,
  stale epoch, cancel (no hang, discard-not-flush, history-once),
  empty stream). Tracer capture via monkeypatching the singleton's
  `path`/`enabled`.
- Evidence: `uv run pytest` -> 163 passed, 2 deselected (live).
- For PH4TSK3: import `speak_streaming_response` from `main` (it is
  module-level); the helper emits SPEAKING itself — the loop must NOT
  emit it on the streaming branch; history is appended by the helper —
  the loop must NOT append on the streaming branch.
