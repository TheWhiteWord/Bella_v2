# Plan: LLM -> TTS streaming (roadmap priority 1)

Source of truth: `tasks/streaming/spec.md` (reviewed 2026-12-15, incl.
Jev-aware seams). Research: `tasks/streaming/research/` ([R1] RealtimeTTS
patterns, [R2] cascade patterns — measured, not inferred). All file paths
below are verified against the current tree.

## Final decisions (spec open questions, resolved here)

1. **Abbreviation shortlist v1**: Dr, Mr, Mrs, Ms, Prof, Sr, Jr, St, vs,
   etc, e.g, i.e, Fig, No, Inc, Ltd, Co, U.S — a module-level constant
   tuple in `remote_tts.py`, one entry per line, so additions are diffs.
2. **Trace fields**: adopt `stream.complete` (true/false) and chunk-index
   fields on `chat.chunk` events in v1 (cheap, and the acceptance criteria
   need truncated replies visible).
3. **History**: raw accumulated text, v1 (unchanged from today; evolution
   rule for barge-in lives in spec seam 4 + roadmap agent-awareness
   principles).

## Phases

- [x] **PH1 — Batch chunker fix** (spec design piece 0) — done 2026-12-16,
  54 tests green; see `phases/PH1-batch-chunker-fix.md` and NOTES.md.
  - `split_text_into_chunks` in `Bella/src/inference/remote_tts.py`:
    number/abbreviation guards (terminator splits only when followed by
    whitespace or a closing quote/bracket that joins the chunk) +
    max-length fallback (~250 chars, cut scanning backwards from the
    limit for the safest boundary; last resort = word boundary).
  - Regression tests in `Bella/tests/inference/test_remote_tts.py`:
    decimals (`3.5`, `12.75`), versions (`v1.2.3`), abbreviations
    (`Dr.`, `e.g.`), ellipsis runs, closing quotes, 300-char unpunctuated
    clause, empty input. Existing 5 chunker tests keep passing.
  - Exit: chunker tests green; **the batch path stops splitting decimals
    (verified bug)**; no other behavior change.
  - Ships flag-independent (strict improvement on both paths).

- [x] **PH2 — Streaming chat layer** (spec design pieces 1-2) — done 2026-12-16,
  73 tests green; see `phases/PH2-streaming-chat-layer.md` and NOTES.md.
  - `generate_stream(...)` in `Bella/src/llm/llama_client.py`: same
    request construction as `generate` but `stream=True`, async
    generator; skip empty deltas and `content=None` chunks [R2 5.3];
    incremental think-strip UPSTREAM of yielded text (a boundary inside a
    thinking block must never be yielded). `generate()` untouched.
  - `stream_chat_response(...)` in `Bella/src/llm/chat_manager.py`:
    wraps `generate_stream` with the existing prompt construction;
    `generate_chat_response()` untouched.
  - Tests: streaming consumer harness against
    `Bella/tests/inference/mock_endpoint.py` (or a streaming twin):
    token assembly, think-tag exclusion mid-stream, empty-delta skip,
    error path (endpoint down mid-stream yields what arrived).
  - Exit: an async generator of clean text deltas exists, tested; the
    non-streaming functions byte-identical.

- [x] **PH3 — Incremental sentence chunker** (spec design piece 3) — done 2026-12-16,
  151 tests green; see `phases/PH3-incremental-chunker.md` and NOTES.md.
  - `StreamingSentenceChunker` class in `Bella/src/inference/remote_tts.py`
    (sibling of the batch function): `feed(delta) -> list[str]`,
    `flush() -> str|None`; whitespace-guarded terminator rule, HOLD on
    trailing delimiter runs, strip + single-space joins, 35-char merge,
    same max cap as PH1's batch function.
  - Parity is the core property: for any text and any delta splitting,
    concatenated output == `split_text_into_chunks(text)`. Tests:
    delta-size independence (1-char, token-sized, whole-string deltas of
    the same input produce identical chunk lists), the 9/9 corpus from
    R2 §1.3, plus PH1's regression corpus.
  - Exit: parity property tests green; chunker has no dependency on
    anything but its input (pure logic, no I/O).

- [x] **PH4 — Streaming consumer + turn-taking seams** (spec design
  piece 4, seams 1-11) — done 2026-12-16, 168 tests green; see
  `phases/PH4-streaming-consumer.md` and NOTES.md.
  - `stream_chat()` accessor in `Bella/src/inference/config.py` beside
    `chat_effort()`; `BELLA_STREAM_CHAT` documented in the module
    docstring. Default ON.
  - Streaming turn in `Bella/main.py` behind the flag: consumer runs as
    an `asyncio.Task` (seam 1) with loop-level turn-id/epoch (seams 2, 8);
    iterate deltas -> chunker -> `clean_response_for_tts(chunk)` ->
    `generate_speech(chunk, stream=True)`; accumulate raw text; flush on
    normal end; DISCARD pending on cancel (seam 3); history append in
    `finally` (seam 4); next turn waits for the old task (500 ms ceiling,
    seam 11); consumer never assumes recorder state (seam 7); works
    pre-first-audio (seam 9). Non-streaming path intact for flag-off.
  - Trace: `chat.first_token` (turn-commit zero-point), `chat.chunk`
    with index, `stream.complete` on end.
  - Tests: flag matrix ON/OFF x (barge-in flag absent = OFF) at least
    ON/ON-seamless, ON/OFF, OFF/OFF; cancellation (no hang, no
    double-speak, pending discarded not flushed, no empty TTS request);
    empty stream; mid-stream error speaks-what-arrived + history append.
  - Exit: all four seam behaviors testable-green; flag OFF equals today
    except PH1's chunker fix.

- [x] **PH5 — Live verification & acceptance** (spec acceptance criteria) — done 2026-12-15;
  acceptance verdict: ALL criteria PASS (see `phases/task/PH5TSK3-jev-contention-acceptance.md`).
  - Run Bella with the trace panel (`--panel`) against the live plane;
    long-answer turns must show `tts.chunk` DURING generation.
  - Measure first audio: streaming vs flag-off on the same prompts;
    log the sequential-sum vs measured comparison [R2 §4.4].
  - Walk the full acceptance checklist in the spec; record results in
    the task's final brief + `phases/NOTES.md` if deviations surface.
  - Update `.env` example / README flag documentation.
  - Post-verification: re-measure Jev cls latency with chat streaming +
    TTS live concurrently (spec's post-Jev note).

## Good code practices

- Match the repo's existing style: type-hinted async functions, module
  docstrings that explain the WHY (see `remote_tts.py`'s header), Google-
  style Args/Returns docstrings, constants at module top
  (`MIN_CHUNK_LENGTH` pattern).
- Additive only: existing functions (`generate`, `generate_chat_response`,
  `split_text_into_chunks`'s callers) keep their signatures and behavior;
  new code is new functions/classes. PH1 changes the batch chunker's
  *output* deliberately (the fix) — nothing else.
- No new dependencies; stdlib + httpx + openai as already used.
- Env flags only through `src/inference/config.py` accessors (the
  `chat_effort()` pattern) — never `os.getenv` scattered in the loop.
- The streaming consumer owns orchestration only; synthesis stays in
  `RemoteTTS`, prompting in `chat_manager`, transport in `llama_client`.
- Keep the seams mechanical: task handle + epoch integer + cooperative
  checks. No event-bus abstractions, no frameworks.

## Good testing practices

- pytest + pytest-asyncio (strict mode: `@pytest.mark.asyncio` on every
  async test), matching `pyproject.toml`; extend the existing test files
  rather than creating parallel ones.
- Mock at the transport seam (the `transport` override pattern already
  used by `RemoteTTS` tests) — no live endpoint in the default suite;
  live checks remain `-m live` and PH5 does them for real.
- Parity as a property test: batch vs incremental on the same corpus,
  including every delta granularity; run the corpus from R2 §1.3.
- Flag tests via `monkeypatch.setenv` (+ the config accessor being
  re-read), covering the matrix; assert today's behavior byte-for-byte
  on flag OFF (except the PH1 chunker corpus).
- Cancellation tests must assert timing ceilings loosely (no wall-clock
  flakiness: assert completion, not ms) and assert observable state:
  pending discarded, history appended once, queue drained, no hang
  (asyncio.wait_for with generous test timeout).
- Every task ends with the full suite green: `uv run pytest` from the
  repo root (testpaths already configured).

## Comments and hygiene

- Comments describe behavior and invariants, never the process that
  produced them; when a decision is non-obvious, cite the research file
  and section (e.g. "[R2 §1.5] cancel discards, never flushes") in one
  line.
- No commented-out code, no `_unused` leftovers, no TODO stubs —
  discoveries and follow-ups go to `phases/NOTES.md` under the right
  task, not into code comments.
- No debug prints; use the modules' existing `logger` objects.
- Minimal diffs: no reformatting or re-indentation of code a task does
  not touch; whitespace changes are not part of this feature.
- Each task leaves the tree green (tests pass, app runs with flag OFF
  behaving as before).

## Working agreement (process — refined 2026-12-15)

**One phase at a time.** Only the current phase has task files. A phase is
tasked (phase file + task files written) only when the previous phase is
implemented, so future tasks are written against actual state, not
predictions — no stale directives.

The agent executing a task reads exactly three documents:
1. **The plan** (`tasks/streaming/plan.md`) — to know the phases, the
   practices, and where the current task fits.
2. **The phase file** (`tasks/streaming/phases/PHn-<name>.md`) — the
   phase's task list in general terms and its exit criteria.
3. **The task file** (`tasks/streaming/phases/task/PHnTSKm-<name>.md`) —
   the detailed directives for the task at hand.

Per task:
- One task at a time, in the phase file's order; a task is done when its
  checklist is complete and the full suite is green.
- Before starting: read `phases/NOTES.md` — entries filed against this
  task, plus any phase-level entries of this or earlier phases.
- After finishing: append a **final brief** to the task file (what was
  done, files touched, test evidence, deviations), and file discoveries
  to `phases/NOTES.md` — under an existing task of this phase if that
  precise, otherwise as a **phase-level entry** naming the future phase
  it concerns (future tasks don't exist yet; when the next phase is
  tasked, its writer must incorporate the phase-level entries first).
