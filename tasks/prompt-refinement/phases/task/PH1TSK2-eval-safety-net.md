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

- [ ] NOTES.md read; PH1TSK1 final brief read.
- [ ] Safety-net test added; passes offline in `make test`.
- [ ] `make test` green overall (311+ passed at this point).
- [ ] Final brief appended to THIS file; discoveries to NOTES.md.
