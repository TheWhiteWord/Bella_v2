# PH1TSK2 — Max-length fallback for the batch chunker

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. `split_text_into_chunks`
splits text for TTS. Even with PH1TSK1's boundary rules, a long
unpunctuated clause (measured: 300 chars) stays one giant chunk — no
audio until the whole thing is synthesized, and a possible TTS input
limit. This task adds the max-length fallback. Do not re-implement or
revisit PH1TSK1's rules; build on the function as you receive it.

**Read first:**
- `tasks/streaming/plan.md` — PH1, practice sections, working agreement.
- `tasks/streaming/phases/PH1-batch-chunker-fix.md` — this phase.
- `tasks/streaming/phases/NOTES.md` — entries for this task (including
  anything PH1TSK1 filed against it), plus phase-level entries.
- PH1TSK1's final brief (same folder) — what actually landed in the code.

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/src/inference/remote_tts.py`
  — `split_text_into_chunks` (as fixed by PH1TSK1) and the new
  `MAX_CHUNK_LENGTH` constant this task adds.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/inference/test_remote_tts.py`
  — extend the same test file.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/tasks/streaming/research/streaming-cascade-patterns.md`
  — section 1.4: max-length fallback design (backward boundary scan,
  merged-buffer cap, hard-split last resort).

## Directives

1. Perform ONLY this task, after PH1TSK1 is complete.
2. Add `MAX_CHUNK_LENGTH = 250` beside `MIN_CHUNK_LENGTH` (constant,
   module top, same style).
3. Fallback trigger: when a segment (or the merged buffer) exceeds
   MAX_CHUNK_LENGTH, cut it by scanning BACKWARDS from the limit for the
   safest boundary, in priority order: sentence terminator -> newline ->
   semicolon/colon -> comma -> word boundary. Never cut inside a number,
   version, URL, or a delimiter run (PH1TSK1's guards apply to the cut
   point too). Emit the cut part; keep the remainder as pending input to
   the normal merge logic.
4. The cap applies to the MERGED buffer, not just raw segments — the
   35-char merge must not produce a 500-char chunk (R2 §1.4).
5. If no safe boundary exists before the limit (rare, e.g. one huge
   token), cut at a word boundary anyway — a prosody break is better
   than audio starvation — and add a debug-level log line.
6. New tests: 300-char unpunctuated clause (split, each chunk <= 250);
   merged-overshoot case (several short sentences that would merge past
   the cap); safe-boundary priority (comma chosen before word boundary
   when both available); a chunk that fits never being cut. Assert
   chunk text and lengths.
7. Full suite green: `uv run pytest`.

## Checklist (for the performer)

- [ ] Read NOTES.md for entries against this task, plus PH1TSK1's brief
- [ ] Read the plan's practice sections
- [ ] MAX_CHUNK_LENGTH constant added
- [ ] Backward boundary-scan fallback implemented (priority order, safe cut)
- [ ] Cap applies to merged buffer too
- [ ] Hard-split last resort with debug log
- [ ] Docstring updated
- [ ] Tests added: long clause, merged overshoot, boundary priority, no-cut case
- [ ] Full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` (task-level or phase-level
      per the NOTES.md conventions — especially anything PH3's parity
      property or PH4's consumer must respect, as a phase-level entry)

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- `MAX_CHUNK_LENGTH = 250` added beside `MIN_CHUNK_LENGTH`.
- `_cut_position(text)` — backward scan from the cap: accepted
  terminator run (reuses `_is_sentence_end`, so abbreviation/number
  guards apply to cut points) -> semicolon/colon -> comma (both require
  whitespace after, excluding `localhost:8000` / `1,000`) -> word
  boundary -> returns 0 (no safe boundary).
- `_split_overlong(segment)` — repeatedly cuts until within cap; hard
  split at 250 with a `logger.debug` line when no boundary exists.
- Merge loop: candidate overshooting the cap flushes the buffer first
  (buffer is always < min_length there, so the flush matches today's
  tail behavior), then a lone over-long segment is cut; cut remainders
  < min_length stay pending for the normal merge.
- Docstring updated (cap behavior).
- 6 tests added: 300-char unpunctuated clause (2 chunks, lengths,
  reconstruction), comma-beats-word-boundary, `e.g.` period never a
  cut point (abbrev guard respected in cuts), merged-buffer overshoot,
  fitting chunk never cut, 300-char single token hard split 250/50.
  Existing 14 chunker tests pass unchanged.
- Evidence: `uv run pytest` -> 54 passed, 2 deselected (live).
- Deviation (noted for PH3): newline is dropped from the scan priority —
  segments can never contain newlines (they end at them), so it was
  dead code in the batch path.
