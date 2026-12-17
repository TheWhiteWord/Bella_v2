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

- [ ] Reading set done (incl. NOTES.md PH1/PH2 entries).
- [ ] Cases file re-keyed per the authoritative table; profile map and
      judge_question deleted.
- [ ] behavioral.py re-coupled (decisions 3-6); no unit ids left in
      evaluation/ (verify with grep).
- [ ] Safety net rewritten; new probe tests added.
- [ ] `make test` green (360 baseline — expect net change from rewritten
      + new tests).
- [ ] Final brief appended to THIS file; discoveries to NOTES.md
      (task-level; phase-level `### PH4` for PH5-relevant findings).
