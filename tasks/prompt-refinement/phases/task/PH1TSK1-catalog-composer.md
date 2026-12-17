# PH1TSK1 — catalog + composer

## Project intro (short)

Bella is a local voice companion. Her system prompt lives in
`Bella/src/config/prompts.yaml` (flat unit map + assembly), composed by
`Bella/src/llm/config_manager.py::PromptConfig`. This task restructures the
file into a category CATALOG (core/persona sections + category-referencing
assembly) and rewrites the composer over it, with BYTE-IDENTICAL assembled
output. Full context: `tasks/prompt-refinement/spec.md` (WS2 + invariants),
`tasks/prompt-refinement/phases/PH1-catalog-restructure.md` (pinned design
decisions — read both BEFORE editing).

One task at a time: do this task only; do not start PH1TSK2. Before editing,
read `tasks/prompt-refinement/phases/NOTES.md` for entries filed against this
task or PH1.

## Files to work with

- `Bella/src/config/prompts.yaml` — restructure into the catalog. Target
  shape (texts byte-preserved; every current comment's intent kept, wording
  updated to the new structure):

  ```yaml
  prompt:
    core:
      spoken_form:      { kind: fixed, text: "..." }   # all 13 core units,
      plain_speech:     { ... }                        # same ids, same texts
      length:           { ... }
      no_ai_preamble:   { ... }
      energy:           { ... }
      trust_listener:   { ... }
      variation:        { ... }
      human_signals:    { ... }
      show_dont_tell:   { ... }
      authentic:        { ... }
      match_moment:     { ... }
      merits:           { ... }
      no_meta_ai:       { ... }
    persona:
      identity:
        kind: required-single
        presets: { bella_self: "<today's self_entity text>" }
      qualities:
        kind: multi
        limit: 5        # declared, ignored by the composer until PH2
        advise: 3
        presets:
          think_for_yourself: "..."   # today's texts, in current assembly order
          direct: "..."
          witty: "..."
          guarded: "..."
          warm: "..."
    assembly:
      - intro: [identity]
      - group: { title: Personality,   bullets: [qualities] }
      - group: { title: Dialogue style, bullets: [no_ai_preamble, length, trust_listener, variation, human_signals, plain_speech, show_dont_tell, energy, spoken_form, authentic] }
      - group: { title: Judgment,      bullets: [match_moment, merits] }
      - group: { title: Boundaries,    bullets: [no_meta_ai] }
    legacy_ids:
      # old unit id -> [category, preset-or-null]; drives get_unit() until PH4
      self_entity: [identity, bella_self]
      think_for_yourself: [qualities, think_for_yourself]
      direct: [qualities, direct]
      witty: [qualities, witty]
      guarded: [qualities, guarded]
      warm: [qualities, warm]
      # core units map 1:1 to their category: spoken_form: [spoken_form, null] etc.
  ```

  A `kind: fixed` core category may carry `text` directly (no presets block).

- `Bella/src/llm/config_manager.py` — rewrite `PromptConfig` over the
  catalog:
  - `get_system_prompt()`: same composition contract (intro lines, then
    `Title:` + `- ` bullets, blank line between blocks, trailing newline).
    `intro:` entries resolve a required-single category to its preset text
    (until PH2: the first/only preset); `bullets:` entries expand a category:
    fixed core -> its one text; multi persona -> ALL presets in declared
    order. Output MUST equal the old function byte-for-byte.
  - `effective_texts(category_id) -> list[str]`: the texts a category
    currently contributes (fixed: `[text]`; required-single: `[preset]`;
    multi: all preset texts in order).
  - `composed_categories() -> dict[str, list[str]]` (insertion-ordered):
    every category in assembly order with its effective texts; raises
    KeyError with the category id for unknown references.
  - `get_unit(unit_id) -> str`: resolve via `legacy_ids` (category + preset)
    or, when the id IS a core category id, its text. Clear error naming the
    unknown id and the catalog path otherwise.
  - Update the module docstring to describe the catalog.

- `Bella/tests/test_prompt_config.py` — keep `GOLDEN_SYSTEM_PROMPT` and
  `test_system_prompt_is_golden` UNCHANGED (byte-identity is the exit
  criterion). Replace the two structural tests with catalog equivalents:
  - every `assembly` reference (intro + bullets) resolves to a declared
    category (core or persona);
    every declared category is reachable from assembly exactly once;
  - no category assembled twice; no orphan categories;
    `composed_categories()` keys match assembly order and
    `effective_texts` values match the texts the golden prompt contains
    (e.g. joined texts of composed_categories reproduce the golden).
- New tests (same file unless they feel misplaced, then
  `Bella/tests/llm/`): `effective_texts` for each kind; `get_unit` resolves
  every legacy id (all 19 old unit ids) and raises on an unknown id.

## Constraints

- Do NOT touch `evaluation/` in this task (TSK2 handles the safety net).
- Do NOT touch unit texts, group titles, group order, bullet order. No new
  units, no removals, no renames of the 19 legacy ids.
- No new dependencies; stdlib + existing imports only.
- Do NOT commit — the orchestrator verifies and commits.

## Checklist

- [x] Read spec WS2 + invariants, PH1 phase file, NOTES.md.
- [x] prompts.yaml restructured per the target shape; texts byte-preserved.
- [x] config_manager.py rewritten over the catalog (4 API functions above).
- [x] test_prompt_config.py: golden untouched; structural tests updated; new
      API tests added.
- [x] `make test` green from the repo root (baseline: 310 passed, 3
      deselected).
- [x] Byte-identity proven: golden test passes WITHOUT editing the literal.
- [x] Final brief appended to THIS file (what was done, files touched, test
      evidence, deviations from the directives).
- [x] Discoveries filed to `phases/NOTES.md` (task-level for this task,
      phase-level `### PH1 (forward-looking)` for anything PH2+ must know).

## Final brief — PH1TSK1 (implemented 2026-12-17)

**What was done.** `Bella/src/config/prompts.yaml` restructured from the flat
`units:` + `tiers:` shape into the category catalog exactly per the target
shape: 13 `kind: fixed` core categories under `core:` (same ids, same texts),
`identity` (`kind: required-single`, preset `bella_self`) and `qualities`
(`kind: multi`, `limit: 5`, `advise: 3`, five presets in current assembly
order) under `persona:`, `assembly:` skeleton referencing category ids only,
and a `legacy_ids:` map (all 19 old unit ids -> [category, preset-or-null]).
`PromptConfig` rewritten over the catalog with the four API functions:
`get_system_prompt()` (same composition contract, output byte-identical —
proven by the golden test passing with the literal untouched),
`effective_texts()` (fixed -> `[text]`; required-single -> first/only preset;
multi -> all presets in declared order), `composed_categories()`
(insertion-ordered, raises `KeyError` naming the unknown id), and
`get_unit()` (legacy map, or direct core-category-id lookup; error names the
id and the catalog path). Module docstring updated to describe the catalog.

**Files touched.**
- `Bella/src/config/prompts.yaml` — catalog restructure; texts, group
  titles, group order, bullet order byte-preserved (verified
  programmatically: all 19 texts compared equal against `git show HEAD`).
  Comments rewritten to describe the catalog; the golden-contract header
  line kept.
- `Bella/src/llm/config_manager.py` — composer rewrite (4 API functions +
  `_categories()` helper); `config_path` stored for error messages.
- `Bella/tests/test_prompt_config.py` — `GOLDEN_SYSTEM_PROMPT` and
  `test_system_prompt_is_golden` byte-untouched (verified via
  `git diff`: no removals inside them). The two old structural tests
  replaced by catalog equivalents (assembly refs resolve; every category
  assembled exactly once, no dupes/orphans; `composed_categories()` keys
  match assembly order and its texts rebuild the golden through the
  skeleton). New API tests: `effective_texts` for fixed /
  required-single / multi / unknown; the 19 legacy ids pinned by name and
  each resolved by `get_unit`; `get_unit` on core category ids directly;
  `get_unit` unknown-id error names id + catalog path;
  `composed_categories` unknown-reference error (temp catalog in
  `tmp_path`). Test module docstring updated to the catalog wording.
  File went 3 -> 13 tests (+10).

**Test evidence.** `make test` from repo root: **320 passed, 3 deselected, 1
warning in 22.06s** (baseline 310 + 10 new; deselected are the live-marker
tests). Golden byte-identity proven without editing the literal. Extra
non-suite verification: every unit id actually referenced by
`evaluation/llm/behavioral_cases.yaml` (12 distinct ids) resolves through the
new `get_unit()` — the harness runs unchanged pending TSK2.

**Deviations.** None from the directives. Minor additions inside scope: the
test module docstring was updated (it described the old units shape);
`test_get_unit_resolves_core_category_ids_directly` pins the directive's
"when the id IS a core category id" branch explicitly; the golden-rebuild
structural test reconstructs the golden from `composed_categories()` +
skeleton rather than only substring-checking texts (both assertions included).
`evaluation/` untouched, as required.
