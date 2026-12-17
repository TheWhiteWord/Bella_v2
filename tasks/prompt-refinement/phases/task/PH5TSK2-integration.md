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

- [x] NOTES.md read; PH5TSK1 final brief read.
- [x] Primary probes resolve from the store; ensure at run start;
      `--build-questions` works.
- [x] Calibration bank shipped + hashed into input_hash.
- [x] Run tests unwrapped per NOTES obligation; integration tests added.
- [x] README updated; `make test` green.
- [x] Final brief appended; discoveries to NOTES.md.

---

## Final brief — PH5TSK2 (harness integration + calibration bank + docs)

**Done.** The question builder is wired into behavioral.py end-to-end;
the calibration bank ships; the docs catch up. mechanics.py untouched,
no app-code changes, nothing committed.

**Files touched**

- `evaluation/llm/behavioral.py` — the integration (details below).
- `evaluation/llm/question_builder.py` — two small changes: (1)
  `CALIBRATION_BANK_PATH` renamed to the file this task names
  (`question_examples.yaml`, not TSK1's provisional
  `calibration_examples.yaml`); (2) build results carry
  `generation_failed` (both builder calls failed — offline), threaded
  through `ensure_questions`' quarantined result (deviation 3 below).
- `evaluation/llm/question_examples.yaml` (new) — the curated bank:
  3 hand-written pass/fail/borderline replies per primary-probed
  category (all 9: identity, qualities, merits, match_moment,
  authentic, spoken_form, length, no_ai_preamble, energy), grounded
  in each category's current composed texts, never replies under
  judgment; hashed into input_hash via `examples_hash`, so editing an
  entry regenerates that category on the next run.
- `evaluation/run_eval.py` — the `--build-questions` argparse flag (the
  CLI's single entry point; behavioral consumes `args.build_questions`).
- `Bella/tests/llm/test_question_integration.py` (new, 12 tests),
  `test_behavioral_probes.py` (primary-gate test rewritten; smoke test
  updated to the new scores.json shape + na), `test_behavioral_profile_wiring.py`
  (the three raises-wrapped run tests unwrapped per the PH4/NOTES
  obligation — completed runs asserted, validate_tts order intact).
- `evaluation/README.md` — flag row + the question-builder section
  (generation, store schema, --build-questions, regeneration
  semantics, provenance, coupling recording) + evaluator/na updates.

**behavioral.py integration**

- `judge_question(..., item=None, context_block="")`: primary probes
  return the ITEM's question verbatim (same text for human sheet, Jev
  and LLM assessor) plus the context block; item=None still raises the
  loud error (updated: names the store path + `--build-questions`).
- `ensure_question_sets` / `resolve_question_sets` / `builder_model_id`:
  ensure runs at run() start over the primary-probed composed subset,
  BEFORE any generation (order pinned by test); resolution looks the
  store up by the CURRENT input_hash and raises for a missing set.
- `--build-questions`: ensure-only — returns before the warm-up with
  `{"model", "generations": 0, "questions": <statuses>}`; quarantines
  reported, never raised in this mode.
- Offline + no valid set + generation unavailable -> the loud
  `_PRIMARY_NOT_BUILT` raise; online quarantine -> run continues, the
  category is marked THINLY COVERED in review.md (no padded items) and
  recorded `{"status": "quarantined"}` without items in the header.
- Review sheet: one line per item `- [category#item id] question` with
  its own A: line; header notes na. needs_history probes: the item's
  judge prompt carries a context block scoped by the item's `context`
  field (`last_user_turn` -> the input; `full_dialogue`/`last_n_turns`
  -> the pre-reply history) — never full history by default.
- Stage 1 both arms judge per item (answers.json keys
  `category#item id` for primary, `category` for secondary; jev
  probabilities likewise); the LLM item prompt is reply-focused
  ([R5] G4/G5) — no bundled category text.
- Stage 2 renders all of a run's verdicts per category (items
  included) and totals via the shared rollup.
- Rollups (collect/report/llm_assessment): item verdicts roll up per
  category; na marked, never scored; hard-constraint items GATE the
  category (PASS impossible, reported as a HARD GATE chip / line,
  separately from the soft rate). Hard flags are read from the
  question sets RECORDED in replies.json at run time (header carries
  builder_model + per-category status + items) — rollups never guess
  from a possibly-drifted store; a legacy/absent header degrades to
  no gating. scores.json: {yes, scored, na, hard_gated} per category.

**Test evidence** — `make test` from repo root:
`420 passed, 3 deselected, 1 warning in 22.54s`
(baseline 407 + 13 new: 12 integration + 1 net from the probes file).
The integration tests are fully offline: a hash-matched fixture store
makes the REAL ensure path bypass with zero model calls; generation,
judge calls, TTS render and Jev decide are monkeypatched.

**Deviations / interpretation calls**

1. Bank filename: the task file names `question_examples.yaml`; TSK1
   had pinned `calibration_examples.yaml`. Task file is authority —
   constant renamed (TSK1 tests monkeypatch the constant, unaffected).
2. decisions 3 vs 6 reconciliation: an online quarantine (generation
   ran, validation culled) marks thinly covered and continues
   (decision 3); the raise fires only for no-valid-set AND generation
   unavailable (decision 6). This needed the `generation_failed`
   signal in question_builder (small addition, documented there).
3. `--build-questions` never raises (quarantines are its report);
   the raise belongs to the evaluation path.
4. The human sheet omits the context block (history is rendered
   above each reply); machine judges get it. Same ITEM text
   everywhere; scaffolding differs by judge.
5. `last_n_turns` maps to the full pre-reply history (no n is carried
   in the item schema); documented in `item_context_block`.
6. report()/collect() answer keys are 4-tuples (test, sample,
   category, item); old results were archived pre-PH4, so no legacy
   parsing is kept (per NOTES).

**Double-check items for the orchestrator**

- First live run needs `--build-questions` online once (store ships
  empty with .gitkeep); the run then bypasses on hash match.
- The bank's borderline entries are my judgment calls — skim
  question_examples.yaml for whether they bound the behaviors the
  way you want.
- A quarantined (thinly covered) primary category is currently
  INVISIBLE to stage 1 (no items -> no questions asked) and visible
  in review.md/replies.json only — decide whether a "thinly covered"
  line should also surface in scores.json/HTML for PH6.
- `docs/README` say the store is committed — question_sets/ ships
  with .gitkeep only until the first live build.
