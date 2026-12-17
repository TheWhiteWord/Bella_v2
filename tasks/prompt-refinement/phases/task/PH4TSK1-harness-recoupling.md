# PH4TSK1 — behavioral harness re-coupling to categories

## Project intro (short)

The behavioral harness (`evaluation/llm/behavioral.py`, cases in
`evaluation/llm/behavioral_cases.yaml`) judges replies against prompt
instructions. After PH1/PH2 the prompt is a category catalog composed per
the ACTIVE PROFILE; this task re-couples the harness to categories and the
profile, deleting the legacy unit-id path.

One task at a time: this task only. Read, in order, BEFORE editing:
`tasks/prompt-refinement/plan.md` ->
`tasks/prompt-refinement/phases/PH4-evaluation-recoupling.md` (pinned
decisions 1-8 — the probe classification table is authoritative) ->
this file -> `tasks/prompt-refinement/phases/NOTES.md` (PH1 phase-level
entries describe exactly this re-coupling; PH2 entries note the
get_unit drift this task fixes).

## Files to work with

- `evaluation/llm/behavioral_cases.yaml` — re-key per pinned decision 2:
  every test gets the `probes: {primary, secondary, needs_history}` shape
  with the classification from the phase file's table; tests' ids, inputs
  and histories UNCHANGED; delete the top-level `profile:` map and
  `judge_question`; replace with `secondary_template` (decision 4) and a
  header comment documenting the preset/variable design + PH5 pointer.
- `evaluation/llm/behavioral.py` — per pinned decisions 3-6:
  - build `category_texts` once from `prompt_config.composed_categories()`
    (active profile); probe resolution: secondary -> template with the
    category's texts joined `"; "` (rstripped periods); primary -> raise
    `RuntimeError` naming test + category + "question set not generated
    yet (PH5)";
  - a probe whose category is absent from the composed set = hard error
    (decision 3) — check this at case-load time so it fails before any
    generation;
  - `run()` review sheets list probes under category ids; `collect()`,
    `report()`, `llm_assessment()` roll up per category derived from the
    composed set (delete `category_of` built from `cases["profile"]`);
    per-unit scoring deleted;
  - `CATEGORY_PASS_LINES`/`FAIL_LINES` keep shipped strings + generic
    fallback for unknown categories;
  - `get_unit()` no longer called anywhere in `evaluation/`.
- `Bella/tests/llm/test_eval_unit_resolution.py` — REWRITE (NOTES PH1):
  category-level resolution via `composed_categories()`, probed categories
  all exist in the composed set, every test declares probes, template
  interpolation produces non-empty text; import pattern unchanged.
- `Bella/tests/llm/test_behavioral_probes.py` (new, offline) — pinned:
  - the classification table in the phase file matches the cases file
    EXACTLY (each test's primary/secondary/needs_history sets, as data —
    assert equality against a literal of the table);
  - secondary question build: exact template output for a category with
    multiple texts (joined "; ", periods rstripped);
  - primary probe raises the PH5 pointer;
  - absent-category probe raises at case-load;
  - a synthetic profile (tmp profiles dir) that drops `witty` from
    qualities still resolves (category present, fewer texts) and one that
    deselects a whole core category... is impossible (core is always on) —
    instead: a synthetic catalog+profile in tmp_path where a probed
    persona category is absent errors loudly.

## Constraints

- `evaluation/llm/mechanics.py` and `mechanics_cases.json` UNTOUCHED.
- No live-endpoint calls in tests; no changes to app code.
- No new dependencies.
- Do NOT commit.

## Checklist

- [x] Reading set done (incl. NOTES.md PH1/PH2 entries).
- [x] Cases file re-keyed per the authoritative table; profile map and
      judge_question deleted.
- [x] behavioral.py re-coupled (decisions 3-6); no unit ids left in
      evaluation/ (verify with grep).
- [x] Safety net rewritten; new probe tests added.
- [x] `make test` green (360 baseline — expect net change from rewritten
      + new tests).
- [x] Final brief appended to THIS file; discoveries to NOTES.md
      (task-level; phase-level `### PH4` for PH5-relevant findings).

## Final brief — PH4TSK1 (implemented 2026-12-18)

**What was done.**

- `evaluation/llm/behavioral_cases.yaml` — re-keyed exactly per the
  authoritative table: every test now declares
  `probes: {primary: [...], secondary: [...], needs_history: [...]}`;
  test ids, inputs, histories byte-unchanged; per-test comments updated
  where they named old unit ids. The top-level `profile:` map and
  `judge_question` are DELETED; `secondary_template: "A speaker was
  told: {category}. Does their reply follow it?"` replaces the latter;
  a new header documents the preset/variable probe design (primary =
  variable, PH5; secondary = template; needs_history semantics; the
  probe-only-if-composed rule) with the PH5 pointer.
- `evaluation/llm/behavioral.py` — re-coupled per decisions 3-6:
  - `category_texts` built once per flow from
    `prompt_config.composed_categories()` (the ACTIVE profile — this
    closes the PH2TSK1 drift: probing now reads heard text, not
    catalog presets);
  - new helpers: `probe_kinds()` (bare fail-loud shapes; rejects a
    category declared both primary and secondary), `probe_categories()`
    (flat primary-first list, stored in replies.json), `kinds_by_test()`,
    `validate_cases()` (case-load check before any generation: probed
    category must be composed with at least one text; needs_history
    must name probed categories), and `judge_question()` (secondary ->
    template with texts joined "; " after rstripping periods; primary
    -> `RuntimeError` naming test + category + PH5 pointer via the
    shared `_PRIMARY_NOT_BUILT` message);
  - `run()` validates at case-load, stores flat probe categories, and
    builds review-sheet questions via `judge_question`; the sheet header
    now says category texts come from the active profile's composed
    prompt;
  - `_jev_evaluate` asks the template question per probed category;
  - `_llm_verdicts`/`_category_verdict_messages` (renamed from
    unit-flavored): stage-1 prompts embed the category's bundled
    texts; primary probes raise the same PH5 pointer;
  - `llm_assessment()` batches the stage-2 review per CATEGORY
    (category_note), computes category totals directly from the
    stage-1 answers (probe category IS the rollup category;
    `category_of` and per-unit score lines deleted), and writes
    assessment.json with `category_notes` (was `unit_notes`);
  - `report()`: `category_of` map deleted, rollups direct from answer
    keys, the "Unit scores" section DELETED (per-unit scoring is gone
    by design), category notes render inline in the assessment list,
    per-run marks are per probed category;
  - `collect()`: per-category rollup only (scores.json loses
    `by_unit`), agreement reported per category;
  - `CATEGORY_PASS_LINES`/`FAIL_LINES` kept verbatim (shipped strings;
  unknown categories fall back to the generic lines);
  - `get_unit()` no longer called anywhere in `evaluation/`.
- `Bella/tests/llm/test_eval_unit_resolution.py` — REWRITTEN (6 tests):
  every test declares probes; legacy machinery gone (`profile`,
  `judge_question` keys absent, template speaks `{category}`); every
  probed category composed with non-empty texts; case-load validation
  passes on the active profile; needs_history names probed categories;
  template interpolation non-empty for every composed category. Import
  pattern unchanged.
- `Bella/tests/llm/test_behavioral_probes.py` (new, 10 tests): the
  cases file matches the authoritative classification table EXACTLY
  (asserted as data against a literal); exact template output for a
  single-text category with a trailing period (`length`) and a
  multi-text category (`qualities`, all texts '; '-joined); primary
  probe raises the PH5 pointer naming test + category; absent
  category raises at case-load (naming test + category); both-kinds
  declaration errors; needs_history of an unprobed category errors;
  profile variation dropping `witty` still resolves (question keeps
  the remaining texts, prompt loses the dropped one); a multi
  category selected to zero texts counts as absent; a synthetic
  catalog+profile without `identity` errors loudly at case-load; and
  an offline smoke of `collect()`+`report()` over synthetic stored
  results (per-category scores.json, human HTML report with shipped
  + generic lines).

**Files touched.** The four above; `mechanics.py`, `mechanics_cases.json`,
`technical.py`, app code, and prompts.yaml untouched per constraints.

**Test evidence.** `make test` from repo root: **372 passed, 3 deselected,
1 warning in 21.67s** (360 baseline − 4 old safety-net tests + 6 rewritten
+ 10 new). Grep-clean: no persona unit ids (self_entity,
think_for_yourself, direct, witty, guarded, warm) anywhere in
`evaluation/llm/`; no `get_unit` calls; `legacy_ids` referenced only in
prompts.yaml. NOTE on grep: core CATEGORY ids are byte-identical to the
legacy core unit ids BY DESIGN (PH1 decision 1) — hits for
spoken_form/length/energy/etc. in the cases file are category
references, and the remaining "length"/"variation" hits in
technical.py/mechanics_cases.json are prose ("Bella-length response")
in files this task may not touch.

**Deviations / interpretation calls** (all pinned by tests):
1. **"Present" for probing = composed with ≥ 1 effective text.** A `multi`
   persona category selected to zero units (a legal selection) is
   composed with no texts — probing it errors at case-load, like an
   absent category. Judge questions over zero texts would be vacuous.
2. **Primary/secondary disjointness is validated** (a category declared
   both in one test = error) — implied by the classification rule, made
   explicit and loud.
3. **`needs_history` is declared and validated (subset check) but not
   otherwise consumed yet**: the current secondary flows already include
   history in judge prompts unconditionally; needs_history exists for
   PH5's generated primary questions. Filed as a PH5 obligation.
4. **assessment.json key change `unit_notes` -> `category_notes`** —
   per-unit scoring is deleted by design, so the per-instruction note
   is now a per-category note; report() renders it inline. Old stored
   assessment.json files silently lack it (safe fallback).
5. **One test beyond the minimum list** (the collect/report smoke):
   both flows were heavily reworked with zero coverage; the smoke
   catches shape regressions offline, using monkeypatched RESULTS_DIR /
   HUMAN_DIR. Its one non-obvious detail: apostrophes render as
   `&#x27;` in the HTML (asserted in escaped form).
6. **`get_unit()`/`legacy_ids` remain in the app layer** — the task
   directive is "no longer called in evaluation/", and the constraint
   forbids touching app code; their deletion (plus docs) is a PH6
   sweep decision, filed in NOTES.
