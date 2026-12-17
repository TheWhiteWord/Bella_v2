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

- [x] Reading set done (incl. NOTES.md PH4 entries).
- [x] question_builder.py per decisions 1–5/7.
- [x] Offline tests green; `make test` green (378 baseline + new).
- [x] Final brief appended to THIS file; discoveries to NOTES.md
      (task-level; phase-level `### PH5` for TSK2-relevant seams).

---

## Final brief — PH5TSK1 (question builder + store)

**Done.** `evaluation/llm/question_builder.py` (standalone, no app or
behavioral.py imports), `evaluation/llm/question_sets/` (+`.gitkeep`),
`Bella/tests/llm/test_question_builder.py` (29 tests, ALL model calls
mocked at the httpx transport boundary via `httpx.MockTransport`, the
pattern already used in Bella/tests/inference/). behavioral.py,
behavioral_cases.yaml and app code untouched; nothing committed.

**What was built**

- Versioned constants: `BUILDER_PROMPT_VERSION`/`VALIDATOR_PROMPT_VERSION`
  ("v1", both prompt constants carry the [R5] G3 checklist), 
  `ITEM_SCHEMA_VERSION` ("v1"), `BUILDER_PARAMS` ({"temperature": 0.1,
  "top_p": 0.9}, mirrors JUDGE_PARAMS; reasoning_effort "none").
- `build_category_questions(category, texts, examples, client, model,
  params=None)`: K=5 candidates per round, at most initial + ONE retry
  with fresh candidates; valid items from both rounds MERGE (cross-round
  dedup via the same near-duplicate check); selection keeps 3–5;
  <3 after retry -> status "quarantined", items [], no exception.
  Records generator, validator, served model snapshot, n_candidates/n_valid.
- `validate_items(candidates, category, texts, client, model)`: per-candidate
  verdicts+reasons. TWO layers: deterministic (schema shape incl. qid
  pattern/context enum/type/polarity/category match, >30-word cap,
  near-duplicate within batch via word-set Jaccard >= 0.75, later item
  rejected, order-stable) then the validator model call for the semantic
  checklist (atomic, positive, unanchored intensifiers, observable, scope,
  near-dup). A candidate survives only if BOTH accept; a failed/malformed
  validator call fails CLOSED (all pending -> reject).
- `input_hash(category, texts, prompt_version, model, params, ex_hash)`:
  sha256 over canonical JSON of whitespace/curly-quote-normalized texts
  (never semantic wording, [R5] 2.2); keys on composed TEXTS not profile
  name (PH4 obligation). `examples_hash(examples)` normalizes the same way.
- Store: `question_sets/<category>.yaml` append-only (`store_entry` keeps
  history; filename sanitized `re.sub(r"[^\w.-]", "_", category)`),
  `find_entry` latest-wins by matching input_hash. Entry schema exactly the
  pinned keys (input_hash, items, n_candidates, n_valid, generator,
  validator, prompt_version, model_snapshot, params, generated_at,
  schema_version).
- `ensure_questions(composed, client, model=None, args=None)`: per category
  bypass (hash match, zero build calls) / create (store empty) /
  regenerate (entries exist, hash differs) / skipped (empty texts) /
  quarantined (built but NOT stored; run continues). Builder model =
  arg, else args.builder_model, else registry `_default_assessor`.
  Validator model = `_validator_model()`: different registry model,
  preferring Lexi_8B, else the builder model.
- `load_examples(category)`: reads `CALIBRATION_BANK_PATH`
  (evaluation/llm/calibration_examples.yaml — authored in TSK2); accepts
  strings or {kind, reply} dicts; missing file/category -> [] so TSK1
  works standalone.

**Test evidence** — `make test` from repo root:
`407 passed, 3 deselected, 1 warning in 21.81s` (baseline 378 + 29 new).
`uv run pytest Bella/tests/llm/test_question_builder.py -q` -> `29 passed`.

**Deviations / interpretation calls**

1. Deterministic-vs-model validation split (decided in PH5 planning):
  schema shape, word cap and near-duplicate are LOCAL deterministic
  checks; only the semantic checklist uses the validator call. Fail-closed
  checks must not depend on a model, and it lets fixture tests prove
  deterministic teeth even when the mocked validator accepts everything.
2. Retry semantics: rounds MERGE (all validated candidates combined,
  deduped), rather than discarding round-1 survivors — maximizes yield,
  all items pass the same bar.
3. `n_candidates` counts dict-shaped candidates only; non-object items
  from the model are dropped before validation (documented in the test).
4. Quarantined builds return items [] (no usable set) but keep n_valid
  for the report; ensure stores nothing for them.
5. The pinned store schema has no field for VALIDATOR_PROMPT_VERSION —
  kept exactly the pinned keys; filed as a NOTES gap (see below).

**Double-check items for the orchestrator**

- `_validator_model` sorts candidate ids and prefers Lexi_8B; confirm the
  Lexi preference is still desired when the registry grows.
- Near-duplicate Jaccard threshold 0.75 with stopword-drop ({the,a,an,
  and,or,of,to}) — aggressive by design ([R5] G10) but worth a sanity pass
  on real generated sets in TSK2.
