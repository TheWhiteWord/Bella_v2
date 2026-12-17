# PH5TSK2 — harness integration + calibration bank + docs

## Project intro (short)

PH5TSK1 built the question-builder machinery (module, store, hashes) —
unwired. This task integrates it: primary probes resolve from the store,
`ensure_questions` runs at eval start, a calibration example bank ships
for the current categories, and the docs catch up.

One task at a time: only after PH5TSK1 is green and verified. Read
NOTES.md first (your PH5 task-level entries + the PH4 standing
obligations).

## Files to work with

- `evaluation/llm/behavioral.py` — per PH5 phase decisions 5–6:
  `judge_question()` resolves primary probes from the store (the
  category's current item set; a set's items are judged per probed test,
  `needs_history` drives the judge prompt's context block per item);
  `run()` calls `ensure_questions(...)` before any generation;
  `--build-questions` flag: ensure-only mode (no reply generation, then
  exit). The old primary-raise stays ONLY for "no valid set and cannot
  generate" (offline without a store), message updated to name the store
  path and the flag.
- `evaluation/llm/question_examples.yaml` (new) — curated calibration
  example bank: 2–4 short items per shipped category (identity,
  qualities, merits, match_moment, authentic, spoken_form, length,
  no_ai_preamble, energy — the categories carrying primary probes),
  each a clear-pass/clear-fail/borderline example of the category's
  behavior, hand-written, never drawn from replies under judgment
  ([R5] G8). File hashed into `input_hash` (examples_hash).
- `evaluation/llm/behavioral.py` review sheets — primary probes render
  each item of the category's set with its own A: line (category +
  item id); rollups aggregate item verdicts into the category score
  (spec WS4 aggregation: hard-constraint items gate, N/A marked).
- `Bella/tests/llm/test_behavioral_profile_wiring.py` — per NOTES PH4
  obligation: the three raises-wrapped run tests drop the wrappers and
  assert completed runs against a mocked store/ensure path.
- `Bella/tests/llm/` — integration tests (mocked model calls):
  primary probe resolution end-to-end (store fixture); ensure called
  before generation; `--build-questions` mode exits before generating;
  item verdicts roll up per category; hard-gate behavior.
- `evaluation/README.md` — question-builder section: what generates,
  the store, `--build-questions`, regeneration semantics, provenance,
  coupling recording (builder/validator/judge models recorded per run).

## Constraints

- `evaluation/llm/mechanics.py` untouched; no app-code changes.
- Offline tests only; no live endpoint calls.
- No new dependencies.
- Do NOT commit.

## Checklist

- [ ] NOTES.md read; PH5TSK1 final brief read.
- [ ] Primary probes resolve from the store; ensure at run start;
      `--build-questions` works.
- [ ] Calibration bank shipped + hashed into input_hash.
- [ ] Run tests unwrapped per NOTES obligation; integration tests added.
- [ ] README updated; `make test` green.
- [ ] Final brief appended; discoveries to NOTES.md.
