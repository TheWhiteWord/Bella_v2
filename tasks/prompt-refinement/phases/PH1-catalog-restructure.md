# PH1 — Catalog restructure

Spec: `tasks/prompt-refinement/spec.md` WS2 (and the invariant contract).
Plan: `tasks/prompt-refinement/plan.md` PH1. Research-independent by design:
no new unit content, no group redesign, no evaluation re-coupling — those are
PH3/PH4, research-gated.

## Goal

`Bella/src/config/prompts.yaml` becomes a CATALOG: categories organized under
`core:` / `persona:` with membership kinds and texts, plus an `assembly:`
skeleton referencing CATEGORY ids. `config_manager.py` composes from
categories. The assembled system prompt for the current (default) persona is
BYTE-IDENTICAL to today's — the golden literal in
`Bella/tests/test_prompt_config.py` does not move in this phase. That
byte-identity is the proof the change is pure structure.

## Design decisions (pinned by the orchestrator; the implementer executes)

1. **Provisional category mapping, deliberately 1:1 for core.** The 13 core
   units each become one `kind: fixed` core category (same id, same text).
   PH3 will re-key content per [R4]/[R2] (merging, splitting, rewording);
   the re-key is expected and cheap because assembly references categories,
   not raw units.
2. **Persona side, two categories.** `identity` (`kind: required-single`,
   one preset `bella_self` = today's `self_entity` text) and `qualities`
   (`kind: multi`, five presets: `think_for_yourself`, `direct`, `witty`,
   `guarded`, `warm`, in current assembly order). `limit`/`advise` metadata
   may be declared now but is ignored by the composer until PH2 (no profile
   selection exists yet); the composer expands `qualities` to ALL its
   presets in declared order.
3. **Legacy unit-id compatibility is data, not code.** prompts.yaml carries
   a `legacy_ids:` map (old unit id -> category [+ preset]) used by
   `get_unit()` so `evaluation/llm/behavioral.py` runs unchanged until PH4
   removes the shim. Old ids in `behavioral_cases.yaml` keep resolving.
4. **Composer API:** `get_system_prompt()` (same output contract), plus
   `effective_texts(category_id) -> list[str]` and
   `composed_categories() -> ordered {category_id: [texts]}` (the
   evaluation-facing surface PH4 builds on).
5. **Structure-only edit:** texts, group titles, group order, and bullet
   order are byte-preserved. Comments in prompts.yaml are rewritten to
   describe the catalog (the header's golden-contract line stays).

## Tasks (one at a time)

- [ ] **PH1TSK1 — catalog + composer** (see `task/PH1TSK1-catalog-composer.md`)
- [ ] **PH1TSK2 — harness safety net** (see `task/PH1TSK2-eval-safety-net.md`;
  tasked only after TSK1 is green and its final brief is verified)

## Exit criteria

- `make test` green (310 baseline tests pass; new tests added by the tasks).
- Golden byte-identical (literal unchanged).
- `effective_texts` / `composed_categories` tested.
- `evaluation/llm/behavioral.py` probes resolve through the legacy map
  (TSK2's safety-net test).
- Final briefs appended to both task files; discoveries filed in NOTES.md.
