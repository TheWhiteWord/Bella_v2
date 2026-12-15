# PH3TSK1 — `StreamingSentenceChunker` + parity property tests

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. PH2 delivers an
async generator of text deltas; PH4 will feed each delta to a chunker
and hand completed chunks to TTS. This task builds that chunker. It
must produce, for any delta stream, exactly the chunks the (PH1-fixed)
batch function `split_text_into_chunks` produces for the concatenated
text — parity is the acceptance property.

**Read first:**
- `tasks/streaming/plan.md` — PH3, "Good code practices",
  "Good testing practices".
- `tasks/streaming/phases/PH3-incremental-chunker.md` — this phase:
  the stability rule and the HOLD rule.
- `tasks/streaming/phases/NOTES.md` — the PH1 phase-level entries
  (binding: reuse the shared predicates; cap-cut pieces bypass the
  merge; batch segment invariant) and the PH2 phase-level entries.
- `Bella/src/inference/remote_tts.py` — `split_text_into_chunks`,
  `_is_sentence_end`, `_cut_position`, `_split_overlong`,
  `ABBREVIATIONS`, `MIN_CHUNK_LENGTH`, `MAX_CHUNK_LENGTH`.
- `tasks/streaming/research/streaming-cascade-patterns.md` — §1.2
  (boundary rules), §1.3 (the parity corpus), §1.4 (cap semantics).

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/src/inference/remote_tts.py`
  — add `StreamingSentenceChunker` as a sibling of the batch function.
  The batch function and its helpers: UNCHANGED.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/inference/test_remote_tts.py`
  — extend with the chunker + parity tests (same file as the batch
  tests, per the plan's extend-don't-create rule).

## Design (fixed — implement as specified)

- `StreamingSentenceChunker(min_length=MIN_CHUNK_LENGTH)` with:
  - `feed(delta: str) -> List[str]` — appends delta to an internal
    pending buffer, extracts completed segments, returns newly
    emitted chunks.
  - `flush() -> List[str]` — end-of-stream: processes the remaining
    pending text with end-of-text semantics and returns the final
    chunks (a list, not `str|None` — a cap-cut tail can be several;
    this deviation from the plan text is deliberate and must be
    recorded in NOTES for PH4).
  - Internal state: the unconsumed pending text and the merge buffer
    (mirroring the batch loop's `current_buffer`).
- Segment extraction in `feed` mirrors the batch scan with ONE
  difference — the stability rule: a boundary match is accepted only
  when it ends strictly before the end of the pending text
  (`match.end() < len(pending)`) and `_is_sentence_end(pending,
  match)` is true with the char after it already in the buffer. A
  match touching the end of the pending text is HELD (its acceptance
  or even its content — `...` growing, `3.` + `5`, more closing
  quotes — depends on future deltas). `flush` then processes held
  boundaries with true end-of-text semantics, exactly like the batch
  function on the same text.
- After consuming a boundary, drop the inter-segment whitespace
  (`pending = pending[match.end():].lstrip()`) — the batch function
  drops it too (segments are stripped before merging).
- The merge+cap fold is step-for-step the batch loop body (buffer +
  segment join, overshoot flushes the buffer, `_split_overlong` for a
  lone over-long segment, cut remainders below min_length stay
  pending, emission at >= min_length). If it helps parity, factor
  the batch loop body into a shared private helper used by BOTH the
  batch function and the chunker — but only if the batch function's
  observable behavior stays identical (its tests must pass unchanged).
- Emission safety invariant: `feed` only returns chunks that no
  future delta can change (completed segments that crossed the merge
  threshold or were cap-cut). The merge buffer is NEVER emitted by
  `feed`; only `flush` emits it.

## Directives

1. Perform ONLY this task.
2. Implement the class per the design above. No I/O, no logging, no
   config reads, no tracer — pure logic over its input.
3. Parity property tests — the core deliverable. For EVERY text in
   the corpus below, and for delta granularities 1-char, 3-char,
   7-char and whole-string:
   `feed`-then-`flush` output == `split_text_into_chunks(text)`
   (same list, element-wise).
   Corpus:
   - The PH1 regression corpus already in the test file (decimals,
     versions, `Dr.`, `e.g.`, ellipsis, closing quote,
     `Hello.World`, 300-char unpunctuated clause, merged overshoot,
     huge single token, empty string).
   - The R2 §1.3 corpus: the four decimal/abbreviation cases, the
     `Hi. How are you? I am fine thanks.` merge case, the
     `Wait... what do you mean by that?` case, and a 300-char
     no-punctuation clause (emitted only at flush — assert that too:
     `feed` returns [] or short lists, `flush` returns the tail).
   - A multi-sentence long answer (>5 sentences, mixed punctuation,
     a decimal and an abbreviation).
4. HOLD-rule unit tests (beyond parity): feeding `"The value is 3."`
   then `"5 more dollars."` never splits `3.5`; feeding `"Wait"`
   then `"..."` then `" ok"` holds the run; a trailing `"Sure?"` is
   emitted by `flush`, not by the last `feed`.
5. Feed of `""` is a no-op returning `[]`; feeding after `flush`
   raises `RuntimeError`.
6. The batch function's observable behavior unchanged: its existing
   tests pass untouched.
7. Full suite green: `uv run pytest`.

## Checklist (for the performer)

- [ ] NOTES.md read (PH1 + PH2 phase-level entries are binding)
- [ ] `StreamingSentenceChunker` implemented per the fixed design
- [ ] Shared predicates reused (no rule restatement); batch helpers unchanged
- [ ] HOLD rule + emission-safety invariant respected
- [ ] Parity property suite over the full corpus x 4 granularities
- [ ] HOLD-rule unit tests; empty-delta no-op; post-flush raise
- [ ] Batch tests pass unchanged; full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` — especially the
      `flush() -> List[str]` deviation as a phase-level entry for PH4

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- `StreamingSentenceChunker` in `remote_tts.py`: `feed(delta) ->
  List[str]`, `flush() -> List[str]`, HOLD on trailing terminator runs,
  `.lstrip()` of inter-segment whitespace (parity with the batch
  segment stripping), `RuntimeError` on feed-after-flush, pure logic.
- Parity made STRUCTURAL by refactoring the batch function into two
  shared helpers, both used by batch and chunker: `_extract_segments`
  (the complete-text scan) and `_merge_step` (the merge+cap fold
  step). The chunker's `flush` is literally `_extract_segments` +
  `_merge_step` over the pending text, so it cannot drift from batch.
- Emission-safety invariant held: `feed` emits only chunks from
  `_merge_step` (merge-threshold or cap-cut emissions); the merge
  buffer is never emitted by `feed`, only by `flush`.
- Batch function refactor: observable behavior identical — all
  existing batch tests pass unchanged.
- Tests: parity property suite, 19 corpus texts x 4 granularities
  (1, 3, 7 chars, whole-string) = 76 cases, green on first run;
  plus HOLD-rule unit tests (3.5-across-deltas, ellipsis run,
  trailing-`?`-emitted-by-flush, 300-char clause only at flush),
  empty-delta no-op, post-flush raise.
- Evidence: `uv run pytest` -> 151 passed, 2 deselected (live),
  10.8 s.
- Deviation (deliberate, per the phase file): `flush()` returns
  `List[str]`, not the plan/spec's `str|None` — a cap-cut tail can be
  several chunks. Filed as a phase-level NOTES entry for PH4.
