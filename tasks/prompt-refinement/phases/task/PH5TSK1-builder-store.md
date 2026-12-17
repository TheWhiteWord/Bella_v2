# PH5TSK1 — builder module + question store + hashes

## Project intro (short)

The behavioral harness probes CATEGORIES; secondary probes use a fixed
template, primary probes currently raise a PH5 pointer. This task builds
the machinery that replaces the raise: the question-builder module, the
versioned per-category question store, and the hash-based
check-before-eval logic. Harness integration is PH5TSK2 — this task does
NOT touch behavioral.py.

One task at a time: this task only. Read, in order, BEFORE editing:
`tasks/prompt-refinement/plan.md` ->
`tasks/prompt-refinement/phases/PH5-question-builder.md` (pinned
decisions 1–5, 7) -> this file -> `tasks/prompt-refinement/phases/NOTES.md`
(PH4 phase-level entries describe the exact seams this task fills).

## Files to work with

- `evaluation/llm/question_builder.py` (new) — per pinned decisions 1–3:
  - `BUILDER_PROMPT` (versioned constant + `BUILDER_PROMPT_VERSION`):
    instructs the model to produce K=5 candidate items in the item schema
    from the category's effective texts + calibration examples, obeying
    [R5] G3 form rules (positive, single-clause, <=30 words, no
    intensifiers, prohibitions as separate positive-observable items);
    strict-JSON-only answer (reuse the `_strip_json` pattern/shape from
    behavioral.py or reimplement locally);
  - `build_category_questions(category, texts, examples, client, model,
    params)` -> validated item set (generation call + validation call +
    selection + one retry; quarantine result when <3 valid);
  - `validate_items(candidates, category, texts, client, model)` ->
    per-candidate verdicts + reasons (checklist per decision 3; the
    validator prompt is a versioned constant too);
  - `input_hash(category, texts, prompt_version, model, params,
    examples_hash)` (decision 4: sha256 over the normalized exact inputs);
  - `ensure_questions(composed, client, model, args)` — the
    bypass/create/regenerate-only-affected procedure over the store
    (decision 5); pure store logic, calls `build_category_questions` only
    for affected categories;
  - store read/write helpers for `question_sets/<category>.yaml`
    (append-only, latest-wins lookup by matching `input_hash`).
- `evaluation/llm/question_sets/` (new dir) — `.gitkeep` only; sets are
  created by runs and committed afterwards (TSK2 documents this).
- `Bella/tests/llm/test_question_builder.py` (new) — ALL model calls
  mocked (no network): input_hash stability (whitespace/quote
  normalization changes nothing semantic; one changed unit changes the
  hash); store round-trip (append keeps history, latest-wins);
  `ensure_questions` granularity (two categories stored, one unit changed
  in one -> exactly one rebuild call, other bypassed; missing -> created);
  validation rejects: bundled question, >30 words, unanchored intensifier,
  double negative, near-duplicate within a set (fixtures);
  selection keeps 3-5 valid items; retry path; quarantine path (<3 valid
  after retry -> marked thinly covered, no exception); item schema shape
  enforcement.

## Constraints

- Do NOT touch behavioral.py, behavioral_cases.yaml, or app code (TSK2).
- No live endpoint calls in tests — mock at the httpx/transport boundary
  following existing patterns in Bella/tests.
- No new dependencies.
- Do NOT commit.

## Checklist

- [ ] Reading set done (incl. NOTES.md PH4 entries).
- [ ] question_builder.py per decisions 1–5/7.
- [ ] Offline tests green; `make test` green (378 baseline + new).
- [ ] Final brief appended to THIS file; discoveries to NOTES.md
      (task-level; phase-level `### PH5` for TSK2-relevant seams).
