# NOTES — prompt-refinement

Deviations and findings, filed per the dev-workflow conventions:

- `### PHnTSKm — <name>` — task-level entry: precise, for an EXISTING task
  of the current phase. What was found, what was changed beyond the task
  file's directives, and why.
- `### PHn (phase-level, forward-looking)` — findings that concern a FUTURE
  phase whose tasks do not exist yet. The writer of the next phase's task
  files must incorporate these first.

No entries yet.

### PH1TSK1 — catalog + composer (implemented 2026-12-17)

- Executed per directives; no discrepancies found against the actual code.
  Byte-identity proven by the golden test with the literal untouched;
  `make test`: 320 passed, 3 deselected (baseline 310 + 10 new tests).
- Deviation (minor, inside scope): `get_unit()` errors name the catalog
  path, which required storing `self.config_path` on `PromptConfig`
  (public attribute, new). `get_unit()` also accepts a core category id
  directly (per directive) — meaning core category ids and legacy core
  ids coincide, so both lookup orders hit the same text.
- Extra verification beyond the suite: the 12 distinct unit ids actually
  referenced by `evaluation/llm/behavioral_cases.yaml` (authentic, direct,
  energy, length, match_moment, merits, no_ai_preamble, self_entity,
  spoken_form, think_for_yourself, warm, witty) all resolve through the new
  `get_unit()` — the harness is green on the shim before TSK2 pins it.

### PH1TSK2 — evaluation harness safety net (implemented 2026-12-18)

- Executed per directives; `evaluation/llm/behavioral.py` needed NO
  changes — it imports cleanly under pytest (the test repeats its two
  sys.path inserts before `import behavioral`); module import makes no
  network calls. `make test`: 324 passed, 3 deselected (PH1TSK1 baseline
  320 + 4 new tests).
- In-scope additions beyond the literal checklist (reasoning in the test
  docstrings): `test_every_test_declares_probes` (behavioral.py reads
  `test["probes"]` directly — KeyError at runtime if absent) and
  `test_probed_units_are_declared_in_the_profile_map` (collect() rolls
  up per category via the profile map — a probed unit missing from it
  silently falls out of every rollup). Both hold today; both are real
  drift hazards the safety net now catches.

### PH1 (phase-level, forward-looking)

Additional findings from TSK2 (complement the entries above):

- **For PH4: `Bella/tests/llm/test_eval_unit_resolution.py` is the file to
  REWRITE, not preserve.** It pins OLD unit ids and the hand-maintained
  `profile:` map — both of which PH4 deletes. When probes re-key to
  category ids and the profile map goes away, these four tests must
  become: probes resolve through `composed_categories()`/`effective_texts()`
  (category-level), plus the same two harness-structure guards
  (every test declares probes; probed CATEGORIES all exist in the
  composed set). The import pattern (two sys.path inserts +
  `import behavioral`) carries over unchanged.
- **behavioral.py has no import guard for cases shape** — it indexes
  `test["probes"]` and iterates `cases["profile"].values()` bare. PH4's
  re-coupling should either keep that bare style (fail loudly) or add
  explicit validation; the offline safety net currently substitutes for
  it at test time.
- **PH1 exit criteria are now all met** (golden byte-identical;
  `effective_texts`/`composed_categories` tested; probes resolve through
  the legacy map; suite green at 324). PH1 is ready for the phase-level
  final brief and the PH2 task files.

From TSK1, for the PH2 task author (profile model) and PH4 task author
(eval re-coupling):

- **PH2 must replace exactly two expansion points in the composer.**
  `effective_texts()` currently expands `multi` to ALL presets in declared
  order and `required-single` to its FIRST preset (both marked "until PH2"
  in code comments). These are the only profile-sensitive branches;
  `get_system_prompt()` and `composed_categories()` already route through
  `effective_texts()`, so wiring the profile there is sufficient.
- **`limit: 5` / `advise: 3` on `qualities` are declared but deliberately
  ignored** by the composer (no profile exists yet). PH2's validation
  (limit enforcement, advised-count) should read them from the category
  dicts, not re-derive them.
- **`_categories()` merges core+persona into one id namespace** and
  `composed_categories()` raises `KeyError` naming an unknown assembly
  reference — a category id collision between `core:` and `persona:`
  sections would silently shadow (last section wins). PH2's load-time
  validation is the right place to make collisions an error.
- **`yaml.safe_load` preserves declaration order** (PyYAML constructs
  mappings in document order on Python 3.7+); the composer relies on this
  for preset order and assembly order. Worth knowing before PH2 adds any
  dict reordering/sorting.
- **For PH4:** legacy core ids are IDENTICAL to their category ids
  (1:1 mapping, `legacy_ids` entries all use `null` presets), so
  re-coupling probes to categories needs no rename for the 13 core
  references in `behavioral_cases.yaml`. Persona probes are different:
  `self_entity` -> category `identity` (preset `bella_self`), and
  `think_for_yourself`/`direct`/`witty`/`guarded`/`warm` are PRESETS of the
  single `qualities` category — a probe on any of them becomes a
  `qualities` probe with the preset's text interpolated, not a 1:1 id map.
