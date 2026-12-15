# PH3 — Incremental sentence chunker

Part of `tasks/streaming/plan.md` (PH3); spec design piece 3. Detailed
directives live in the task file under `task/`.

**Scope**: `StreamingSentenceChunker` in `remote_tts.py` —
`feed(delta) -> list[str]` plus `flush()`, turning a delta stream into
the same chunks the (fixed) batch function produces for the full text.
Pure logic: no I/O, no config, no tracer — PH4 wires it into the loop.

**Core property — parity**: for ANY text and ANY way of splitting it
into deltas, the concatenated chunker output equals
`split_text_into_chunks(text)`. Parity is structural, not simulated:
the chunker reuses the batch function's predicates
(`_BOUNDARY_RE`, `_is_sentence_end`, `_split_overlong`,
`ABBREVIATIONS`) instead of restating their rules.

**Stability rule** (what makes incremental emission safe): a chunk is
emitted by `feed` only when no future delta can change it — completed
segments that crossed the 35-char merge threshold or were cap-cut.
A trailing terminator run is HELD until the next delta or `flush`
decides it (the "..." / "3." + "5" cases). `flush` applies end-of-text
semantics and returns the remaining chunks (a list — cap cuts can make
the tail more than one; deliberate deviation from the plan's
`str|None`, recorded in NOTES).

## Tasks (in order)

- [x] **PH3TSK1 — `StreamingSentenceChunker` + parity property tests**:
  the class (feed/flush, HOLD rule, merge + cap fold identical to the
  batch loop) and the property suite (delta-size independence over the
  PH1 regression corpus + R2 §1.3 corpus).

## Phase exit criteria (met 2026-12-16)

- Parity property holds: same chunk lists for 1-char, ~3-char,
  ~7-char and whole-string delta feeds, on every corpus text.
- The chunker has no dependency on anything but its input (no I/O,
  no config, no logging in the hot path).
- `split_text_into_chunks` and its helpers unchanged.
- The full suite is green (`uv run pytest`).
