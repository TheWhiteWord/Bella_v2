# PH2TSK1 — profile model + composer wiring

## Project intro (short)

Bella's prompt is a category catalog (`Bella/src/config/prompts.yaml`:
`core:` fixed categories, `persona:` categories with kinds/presets, a
category-referencing `assembly:`) composed by
`Bella/src/llm/config_manager.py::PromptConfig` (PH1). This task adds the
PROFILE layer: named persona selections that drive persona-category
expansion, with load-time validation. The default profile must keep the
assembled prompt BYTE-IDENTICAL.

One task at a time: this task only. Read, in order, BEFORE editing:
`tasks/prompt-refinement/plan.md` (practices) ->
`tasks/prompt-refinement/phases/PH2-profile-model.md` (pinned decisions) ->
this file -> `tasks/prompt-refinement/phases/NOTES.md` (ALL PH1 phase-level
entries — they are mandatory for this task; the composer's two
profile-sensitive branches and the catalog-namespace collision hazard are
described there).

## Files to work with

- `Bella/src/config/profiles/bella.yaml` (new) — the shipped default
  profile: `name: bella`, `active: true`, `tts: {model: null, voice: null}`,
  and selections ABSENT (defaults apply: identity -> its only preset,
  qualities -> all presets in declared order) — or explicit selections equal
  to the defaults; either way the composition must be byte-identical. Header
  comments document the schema.

- `Bella/src/llm/profile_manager.py` (new) — `ProfileConfig` per phase-file
  decision 1/3/4/5:
  - load every `profiles/*.yaml`; exactly one `active: true` across all
    files (0 or >1 = load error naming the files);
  - validate selections against the catalog: unknown category id, unknown
    preset id, multi count over `limit` = errors (name the id/file);
    char budgets = warnings; `opposes:` (catalog preset metadata, may be
    absent everywhere today) — selecting two opposing presets = error;
    `warnings()` returns the (currently empty) cross-category tension
    list;
  - spoken-form normalization on custom/edited persona text: reject
    markdown emphasis, bullet/numbered lists, emoji, URLs, and SSML-ish
    tags (`<...>`) with an error listing what was found (persona text is
    spoken; [R3] guardrail). Plain punctuation stays legal.
  - accessors the composer needs: `selections()`, and per-category
    `selected_units(category_id)` returning the ordered effective entries
    (preset text / edited text / custom text), defaulting per phase-file
    decision 3 when the category is absent.

- `Bella/src/llm/config_manager.py` — wire the profile into the two
  profile-sensitive branches (NOTES PH1: `effective_texts()`
  required-single and multi). `PromptConfig.__init__` gains an optional
  `profile` argument (a `ProfileConfig`); default: load the active profile
  from the default profiles dir. `fixed` core ignores the profile.
  Unknown category kinds still raise loudly. Module docstring updated.

- `Bella/src/config/prompts.yaml` — add the budget/limit metadata per
  phase-file decision 2 (`budget_units`, `budget_total` on identity
  ~400–600 total and qualities ≤200 per unit / ≤800 total; declare as
  `budget_units: 600` etc. with a comment mapping to the [R3] table).
  NO text changes, NO assembly changes — golden stays byte-identical.

- `Bella/tests/llm/test_profile_config.py` (new) — at minimum:
  - default profile composes byte-identically (reuse/compare against the
    golden literal from `test_prompt_config.py` — import it, do not copy);
  - a temp profiles dir with a second profile (edited preset text, one
    custom unit, reordered/trimmed multi selection, explicit variant/
    optional selections for absent kinds do not crash) composes
    correctly — assert the exact expected assembled text for a small
    synthetic catalog in `tmp_path`, plus one integration assert on the
    real catalog (e.g. dropping `witty` from qualities changes exactly
    that line);
  - validation errors: 0 active profiles, 2 active profiles, unknown
    preset, unknown category, multi over limit, opposing presets
    (synthetic catalog with `opposes:`), custom text with a bullet list;
  - budget warning path (over-budget custom text warns, does not raise).

## Constraints

- Do NOT touch `evaluation/` or `main.py` (voice wiring is PH2TSK2).
- Do NOT change unit texts, assembly, or the golden literal.
- No new dependencies. `yaml` and stdlib only.
- Do NOT commit — the orchestrator verifies and commits.

## Checklist

- [x] Reading set done (plan -> PH2 phase file -> this file -> NOTES.md).
- [x] bella.yaml + profile_manager.py + config_manager wiring per the
      pinned decisions.
- [x] prompts.yaml metadata added (texts untouched).
- [x] test_profile_config.py written; `make test` green (324 baseline +
      new).
- [x] Byte-identity: golden test passes WITHOUT editing the literal.
- [x] Final brief appended to THIS file; discoveries to NOTES.md
      (task-level entry; phase-level `### PH2` for PH3/PH4-relevant
      findings).

## Final brief — PH2TSK1 (implemented 2026-12-18)

**What was done.** The profile layer, per the pinned decisions:

- `Bella/src/llm/profile_manager.py` (new): `ProfileConfig` loads every
  `profiles/*.yaml`, enforces exactly one `active: true` (0/none and >1
  both error naming the files), validates the ACTIVE profile's selections
  against the catalog, and exposes `selections()`,
  `selected_units(category_id)` (ordered effective texts: preset /
  edited-preset / custom; absent selection = declared default —
  required-single -> its only preset, multi -> all presets in declared
  order), `warnings()` (budget + under-advise advisories; cross-category
  tension data ships empty as `TENSIONS = []`), and a `tts()` accessor
  (returns `{model, voice}`, None = keep .env — for PH2TSK2).
  Load-time validation is fail-loud (`ProfileConfigError`, always naming
  id + profile file): core/persona id collision; unknown category id;
  unknown preset id; selection-shape mismatches; multi over `limit`;
  mutually opposing presets (`opposes:` preset metadata, presets may be
  mappings `{text, opposes}`); duplicate preset selection in multi;
  empty custom/edited text; spoken-form violations on custom/edited
  text (markdown emphasis `*`/`_`, bullet/numbered lists, emoji, URLs,
  SSML-ish `<...>` tags — error lists every construct found; plain
  punctuation stays legal). Char budgets (`budget_units` /
  `budget_total`) and the multi `advise`d count are warnings, never
  load errors; both are checked over each persona category's EFFECTIVE
  units (defaults materialized, so bad catalogs fail too).
- `Bella/src/config/profiles/bella.yaml` (new): shipped default profile
  (`name: bella`, `active: true`, `tts` nulls, NO selections) — the
  catalog defaults then reproduce the pre-PH2 composition
  byte-identically. Header documents the full selection schema.
- `Bella/src/llm/config_manager.py`: `PromptConfig.__init__` gains an
  optional `profile` argument (default: the active profile, validated
  against this catalog); `effective_texts()` wires the profile into
  exactly the two profile-sensitive branches — required-single and
  multi now go through `profile.selected_units()`; `fixed` core ignores
  the profile; unknown kinds still raise loudly. `get_unit()` now
  normalizes mapping-form presets (returns `text`) so `opposes:`
  metadata on real presets cannot leak dicts to the harness. Module
  docstring updated.
- `Bella/src/config/prompts.yaml`: metadata only — `budget_units: 600`
  on identity and `budget_units: 200` / `budget_total: 800` on
  qualities, with comments mapping to the [R3] table; the persona
  section comment updated (it said limit/advise are "ignored until
  PH2"). Verified programmatically: all texts byte-preserved,
  assembly identical.
- `Bella/tests/llm/test_profile_config.py` (new, 26 tests): default
  profile composes the golden (imported from test_prompt_config.py, not
  copied) with empty warnings; catalog defaults materialized; second
  profile over a synthetic catalog composes the exact expected text
  (edited preset + custom unit + reordered/trimmed multi + tolerated
  scalar selections); real-catalog integration (dropping `witty`
  changes exactly that line); scalar selections for absent kinds
  tolerated on the real catalog; error paths (no files, 0 active, 2
  active, unknown preset x2, unknown category, core-fixed selection,
  scalar on persona, over limit, list on required-single, duplicate
  preset, opposing presets, no unambiguous default, id collision,
  bullet list, URL+emoji+SSML named together, markdown emphasis);
  plain punctuation legal; over-budget warns but composes;
  under-advise warns.

**Files touched.** The five above; nothing else (`evaluation/` and
`main.py` untouched per constraints).

**Test evidence.** `make test` from repo root: **350 passed, 3 deselected,
1 warning in 21.95s** (324 baseline + 26 new). Golden byte-identity: the
13 PH1 prompt tests pass with the literal untouched; default composition
is the profile-driven path (`PromptConfig()` loads `bella.yaml`).

**Deviations / interpretation calls** (directive ambiguity resolved,
reasoning in each case):
1. **Scalar-selection tolerance rule.** "Explicit variant/optional
   selections for absent kinds do not crash" vs "unknown category id =
   error" conflict for e.g. `fillers: in`. Resolution: scalar-shaped
   selections are tolerated and ignored when the category is core or
   unknown (the spec's own WS1 example profile carries `length:
   balanced` / `fillers: in` against today's catalog); dict/list-shaped
   selections (persona machinery) on unknown or core categories remain
   errors; a scalar against an existing PERSONA category is an error.
   Pinned by tests on both sides.
2. **Only the active profile is validated** (a broken draft in the dir
   does not block the app); activating it fails at the next load.
3. **Under-advise multi selection warns** (spec invariant 3: "the
   composer enforces the limit, advises on the count") — added beyond
   the task's explicit test list, pinned by test.
4. **Duplicate preset in multi = error** (fail-loud spirit; not in the
   directives), pinned by test.
5. **Identity's [R3] budget is a ~400–600 range; only the 600 upper
   bound is declared/enforced** (`budget_units: 600`) — the pinned
   schema has no key for a lower bound; the lower advisory is a comment
   in prompts.yaml.
6. **The composer still raises loudly on `variant`/`optional` kinds**
   (no catalog declares them; PH3 adds kinds + their expansion
   together — scalar selections are already stored raw for that).
7. `get_unit()`'s preset normalization (mapping-form presets) is a
   forward-compat fix, not a behavior change today (all real presets
   are plain strings).
