# PH1 — Batch chunker fix

Part of `tasks/streaming/plan.md` (PH1); spec design piece 0. This file
lists the phase's tasks in general — detailed directives live in the
task files under `task/`.

**Why first**: the verified bug — `split_text_into_chunks` splits
decimals ("3.5" spoken as "three" then "five") and has no max-length
fallback. Fixing the batch function first means the incremental chunker
(PH3) has correct rules to be par against, and the fix ships
flag-independent: a strict improvement on both paths.

## Tasks (in order)

- [x] **PH1TSK1 — number-safety guards**: terminator-only-after-
  whitespace rule + abbreviation shortlist + regression tests.
- [x] **PH1TSK2 — max-length fallback**: cap chunk length with a
  backward boundary scan + tests.

## Phase exit criteria (met 2026-12-16)

- The batch path no longer splits decimals, versions, or known
  abbreviations (verified by tests; today it FAILS the decimal case).
- A 300-char unpunctuated clause is no longer one giant chunk.
- All existing tests pass; the full suite is green.
- No behavior change beyond the two fixes (existing chunker tests keep
  passing unchanged).
