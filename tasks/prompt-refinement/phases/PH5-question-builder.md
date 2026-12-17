# PH5 — Question builder role

Spec: `tasks/prompt-refinement/spec.md` WS4 (variable questions, storage,
check-before-eval — all [R5]-grounded). Plan: `plan.md` PH5. Research: [R5]
landed (rules G1–G15 adopted in the spec); no [R4] dependency.

## Goal

A question-builder role in `evaluation/llm/` that generates, per category, a
validated set of 3–5 ATOMIC yes/no judge questions from the category's
current effective texts (the active profile's composed categories), stored
as versioned artifacts with provenance, plus the check-before-eval
procedure: hash-matched bypass / missing-create / changed-regenerate-only-
affected. Primary probes in the behavioral harness resolve through this
store instead of raising.

## Pinned decisions

1. **New module `evaluation/llm/question_builder.py`** — the builder role.
   One builder call per category: input = category id + effective texts +
   2–4 calibration examples (a curated, hand-written bank per shipped
   category — [R5] G8; NEVER replies under judgment); request = K=5
   candidate items covering the category's observable behaviors; output =
   strict JSON list of items in the schema below. Builder model = the
   registry's default assessor (`Qwen3_8B`), low temperature
   (reuse `JUDGE_PARAMS`), `reasoning_effort: none`.
2. **Item schema** ([R5] G7, trimmed to what the harness consumes):
   `{question_id, category, behavior, question, type: "binary",
   context: "none"|"last_user_turn"|"last_n_turns"|"full_dialogue",
   polarity: "yes_good", hard: bool}`. `question_id` = `{category}-{n}`
   (stable within a set, never across versions). Questions: positive,
   single-clause, ≤30 words, no unanchored intensifiers, no double-barrels;
   prohibitions become separate positive-observable items ([R5] G3).
   The builder prompt template is a versioned module constant
   (`BUILDER_PROMPT_VERSION`).
3. **Validation before acceptance** ([R5] G9): a validator model call
   (different registry model when available — `Lexi_8B` — else the builder
   model, recorded either way) screens every candidate against the
   checklist (atomic, ≤30 words, no "and/or" bundles, positive phrasing,
   scope/context declared, no near-duplicates within the set, no
   unanchored intensifiers). Selection keeps 3–5 validated, deduplicated
   items; one retry (fresh candidates) if fewer than 3 survive; still
   short → quarantine report (category marked thinly covered, run
   continues without it — fail closed per [R5], but a missing set does not
   kill an evaluation run).
4. **Store `evaluation/llm/question_sets/<category>.yaml`**, committed
   ([R5] §2.2): one file per category; APPEND-only entries (immutable
   versions, latest wins):
   `{input_hash, items, n_candidates, n_valid, generator, validator,
   prompt_version, model_snapshot, params, generated_at, schema_version}`.
   `input_hash` = sha256 over: category id + normalized effective texts
   ([R5]: whitespace/quote normalization; the exact texts fed to the
   builder) + `BUILDER_PROMPT_VERSION` + builder model id + params +
   example-bank hash. Keys on composed TEXTS, not the profile name
   (NOTES PH4: two profiles composing identical texts share a set).
5. **Check-before-eval `ensure_questions(categories, args)`**: per probed
   category with primary probes — stored entry exists and `input_hash`
   matches → bypass; missing → generate+validate+store; differs →
   regenerate ONLY that category (others untouched, provenance kept).
   Called automatically at `run()` start (before any generation) and
   available standalone via a `--build-questions` flag (ensure-only, no
   reply generation, for explicit curation).
6. **Harness integration**: `judge_question()` resolves primary probes
   from the store (set for that category — items apply per probed test;
   [R5] G1's coverage risk is accepted for v1: the set is
   category-general, tests declare `needs_history` per probe). A primary
   probe whose category has NO valid stored set and generation is not
   available (offline) raises the old loud error with the PH5 pointer
   updated to name the store path.
7. **Live calls only where they belong**: generation/validation model
   calls hit the live plane and are never exercised by tests — tests mock
   them; hash logic, store round-trips, validation parsing, and
   regeneration granularity are fully offline-testable.
8. **NOTES obligations carried**: the three raises-wrapped run tests in
   `test_behavioral_profile_wiring.py` drop their wrappers and assert
   completed runs once primary probes resolve from a (mocked) store.

## Tasks (one at a time)

- [ ] **PH5TSK1 — builder module + store + hashes** (`task/PH5TSK1-builder-store.md`)
- [ ] **PH5TSK2 — harness integration + calibration bank + docs** (`task/PH5TSK2-integration.md`;
  tasked only after TSK1 is green and verified)

## Exit criteria

- `make test` green; live generation mocked in tests.
- Changing one unit in the active profile regenerates ONLY that category's
  set; unchanged entries untouched (tested).
- The validator rejects a deliberately bundled/vague/overlong question
  (fixture-tested).
- Primary probes resolve end-to-end from a store; `--build-questions` works.
- Final briefs appended; discoveries filed in NOTES.md.
