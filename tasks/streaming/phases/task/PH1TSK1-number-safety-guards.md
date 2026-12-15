# PH1TSK1 — Number-safety guards for the batch chunker

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. Text destined for
TTS is split into sentence-sized chunks by `split_text_into_chunks`.
Today that function splits on every `.?!` run, so it cuts decimals and
abbreviations into separate chunks and the voice reads "3.5 dollars" as
two numbers. This task fixes the boundary rules. The behavior change is
INTENTIONAL (it is the bug fix); everything else must stay identical.

**Read first:**
- `tasks/streaming/plan.md` — PH1, "Good code practices",
  "Good testing practices", "Comments and hygiene", "Working agreement".
- `tasks/streaming/phases/PH1-batch-chunker-fix.md` — this phase.
- `tasks/streaming/phases/NOTES.md` — entries for this task, plus any
  phase-level entries.

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/src/inference/remote_tts.py`
  — `split_text_into_chunks` (top of file, ~lines 41-77) and
  `MIN_CHUNK_LENGTH`. This is the function to fix. Its docstring
  documents the intended behavior; update it to match the new rules.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/inference/test_remote_tts.py`
  — the chunker tests (5 today: short single, merge, long-separate,
  no-punctuation, empty). Extend this file; do not create a new one.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/tasks/streaming/research/streaming-cascade-patterns.md`
  — section 1.2/1.3: the boundary rules and the measured evidence
  (including what the current code does wrong).

## Directives

1. Perform ONLY this task. Do not start PH1TSK2 (max-length fallback) —
   it is a separate task.
2. Boundary rule to implement: a terminator `.?!` (or `\n`) ends a
   segment ONLY when followed by whitespace, end-of-text, or a closing
   quote/bracket (which joins the segment). A period not followed by
   whitespace never splits — this alone fixes `3.5`, `v1.2.3`,
   `Hello.World` run-ons.
3. Abbreviation guard: when the token before the period is a known
   abbreviation (case-insensitive), the period does not end a segment
   even with whitespace after it. Module-level constant, one entry per
   line, exactly this list from the plan:
   `Dr, Mr, Mrs, Ms, Prof, Sr, Jr, St, vs, etc, e.g, i.e, Fig, No, Inc,
   Ltd, Co, U.S`.
4. Keep the existing merge logic (35-char merge, strip, join) — this
   task only changes WHERE boundaries are, not how segments merge.
5. New regression tests (extend the existing test file): decimals
   (`3.5`, `12.75`), versions (`v1.2.3`), abbreviations (`Dr. Smith`,
   `e.g.`), ellipsis runs (`Wait... what?`), closing quotes/brackets
   (`"Stop that."` — the quote belongs to its sentence). Assert chunk
   TEXT, not just counts.
6. Full suite green: `uv run pytest` from the repo root.

## Checklist (for the performer)

- [ ] Read NOTES.md for entries against this task and phase-level entries
- [ ] Read the plan's practice sections
- [ ] Abbreviation constant added (one per line, plan's list)
- [ ] Whitespace-guarded terminator rule implemented (closing quotes/brackets join)
- [ ] Docstring updated to describe the new rules
- [ ] Regression tests added for decimals, versions, abbreviations,
      ellipsis runs, closing quotes — asserting chunk text
- [ ] The 5 existing chunker tests pass unchanged
- [ ] Full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` (this task if precise,
      otherwise a PH-level entry naming the future phase concerned)

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- `split_text_into_chunks` rewritten around a boundary scanner:
  `_BOUNDARY_RE` (`[.!?\n]+["')\]]*` — terminator run plus joining
  closers) + `_is_sentence_end` (whitespace/end-of-text rule +
  abbreviation guard via `ABBREVIATIONS` and `_TOKEN_BEFORE_RE`).
  Merge logic (35-char, strip, single-space join) untouched.
- Docstring updated to describe the new rules.
- 9 regression tests added (decimals x2 incl. the spec's `3.5` example,
  versions, `Dr.`, `e.g.` x2, ellipsis, closing quote, `Hello.World`),
  all asserting chunk text; the 5 existing chunker tests pass unchanged.
- Evidence: `uv run pytest` -> 48 passed, 2 deselected (live).
- Deviation (one, deliberate): newline runs ALWAYS split (no
  whitespace check on the char after `\n`), per R2 §1.3's measured
  rule (`[.!?]+["')\]]*\s+|\n+`); the task text lumps `\n` into the
  whitespace rule, but that would change today's behavior for
  `"line1\nline2"` and newlines are deliberate breaks. The resulting
  segments still merge as today.
- For PH3: the token-extraction regex is `([\w.]+)\s*$` on the text
  before the terminator — it yields `e.g`, `U.S`, `12`, `that`; the
  incremental chunker must use the same rule and the same
  `ABBREVIATIONS` constant for parity.
