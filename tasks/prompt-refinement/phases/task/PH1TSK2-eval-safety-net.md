# PH1TSK2 — evaluation harness safety net

## Project intro (short)

After PH1TSK1, the prompt is a category catalog; the behavioral evaluation
harness (`evaluation/llm/behavioral.py`) still speaks OLD unit ids
(`probes:` in `behavioral_cases.yaml`, resolved via `PromptConfig.get_unit()`
through the legacy map). This task adds an OFFLINE safety net so the harness
cannot silently drift from the catalog, without touching the harness's
runtime design (that is PH4).

One task at a time: do this task only, and only after PH1TSK1 is green and
verified. Before editing, read `tasks/prompt-refinement/phases/NOTES.md`.

## Files to work with

- `Bella/tests/llm/test_eval_unit_resolution.py` (new) — offline test:
  - import `evaluation/llm/behavioral.py` (it inserts repo paths itself;
    if the import is awkward in pytest, add the two path inserts the
    module performs to the test via `sys.path` — no changes to
    behavioral.py's structure);
  - load `evaluation/llm/behavioral_cases.yaml`;
  - assert every unit id in every test's `probes:` and every unit id in the
    `profile:` map resolves through `PromptConfig.get_unit()` (no KeyError);
  - assert the resolved text is non-empty and equals the catalog text
    (get_unit already returns catalog text; this pins the contract).
- `evaluation/llm/behavioral.py` — ONLY if the import or path handling
  genuinely breaks under pytest: minimal fix, documented in the final brief.
  Otherwise do not touch it.

## Constraints

- No changes to behavioral_cases.yaml content (ids stay old-style until PH4).
- No live-endpoint code paths executed in tests (offline only).
- Do NOT commit — the orchestrator verifies and commits.

## Checklist

- [x] NOTES.md read; PH1TSK1 final brief read.
- [x] Safety-net test added; passes offline in `make test`.
- [x] `make test` green overall (311+ passed at this point).
- [x] Final brief appended to THIS file; discoveries to NOTES.md.

## Final brief — PH1TSK2 (implemented 2026-12-18)

**What was done.** New offline test
`Bella/tests/llm/test_eval_unit_resolution.py` (4 tests) pinning the
harness-to-catalog contract through `PromptConfig.get_unit()`:
- `test_profile_map_unit_ids_resolve_through_get_unit` — every unit id in
  behavioral_cases.yaml's `profile:` map resolves, non-empty, and equals
  the catalog text (derived independently from `legacy_ids` →
  core `text` / persona `presets[preset]`);
- `test_probe_unit_ids_resolve_through_get_unit` — same for every unit id
  in every test's `probes:`;
- `test_every_test_declares_probes` — behavioral.py reads
  `test["probes"]` directly (KeyError at runtime if absent), so a test
  without probes is pinned as drift;
- `test_probed_units_are_declared_in_the_profile_map` — collect() rolls
  verdicts up per category via the profile map, so a probed unit missing
  from it would silently fall out of every rollup.

`behavioral.py` import: no changes needed — the module self-bootstraps
(REPO_ROOT/Bella + evaluation/llm path inserts at import); the test
repeats exactly those two inserts before `import behavioral`. Import is
offline-safe (module level defines constants/functions only; no network
calls). `behavioral.py` and `behavioral_cases.yaml` untouched.

**Files touched.**
- `Bella/tests/llm/test_eval_unit_resolution.py` — new (only file).

**Test evidence.** `make test` from repo root: **324 passed, 3 deselected,
1 warning in 21.11s** (PH1TSK1 baseline 320 + 4 new tests; the task file's
"311+" estimate assumed roughly one test — four were needed to pin the
directed assertions plus the two harness assumptions they rest on).

**Deviations.** None from the directives; two in-scope additions beyond the
literal checklist (the every-test-declares-probes and
probed-units-in-profile-map tests), both pinning runtime assumptions
behavioral.py already makes — reasoning documented in the test docstrings
and above. `evaluation/` untouched, as required.
