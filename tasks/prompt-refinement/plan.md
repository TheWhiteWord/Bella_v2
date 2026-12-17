# Plan: prompt rework — persona profiles, prompt restructure, category-agnostic evaluation

Source of truth: `tasks/prompt-refinement/spec.md` (DRAFT v1, 2026-12-17).
Research: [R1] voice-first prompting, [R2] human-like written conversation —
landed. [R3] persona-definition taxonomy, [R4] prompt structure/sequencing,
[R5] eval question generation — delegated to Hermes researcher 2026-12-17,
pending; phase content marked **[R3/R4/R5]** is finalized only after they land.

Rules: one phase at a time; task files are written against actual state after
the previous phase is green; NOTES.md phase-level entries are read first when
tasking a new phase.

## Phase order rationale

Structure first (catalog + composer), then profiles on top of it, then the
prompt content/skeleton rework (research-gated), then evaluation
re-coupling, then the question builder, then reports/wiring. Each phase keeps
the repo green: goldens are updated in the same commit as the deliberate
change they pin (per `prompts.yaml` header contract).

## Phases

- [x] **PH0 — Tier classification** (superseding spec in git history,
  commit b91dce2) — done 2026-12-17, tests green (302 passed). Its settled
  decisions are carried into spec.md §Prior work; the `tiers:` metadata is
  removed by PH1's catalog structure.

- [ ] **PH1 — Catalog restructure** (spec WS2, research-independent)
  - `Bella/src/config/prompts.yaml`: flat `units:`/`tiers:` → `core:` /
    `persona:` category sections (kind, texts/presets, limits) + `assembly:`
    skeleton referencing category ids.
  - `config_manager.py`: composer over categories; `get_unit()` →
    `effective_texts()` / `composed_categories()`.
  - Shipped default profile reproduces current prompt semantics; golden in
    `Bella/tests/test_prompt_config.py` updated in the same commit.
  - Exit: all tests green; assembled prompt for the default profile is
    well-defined and golden-pinned; no evaluation wiring changed yet
    (behavioral harness temporarily reads via a compatibility shim, removed
    in PH4).

- [ ] **PH2 — Profile model** (spec WS1, partially [R3]-gated on limits)
  - `Bella/src/config/profiles/<name>.yaml` schema + loader; one active
    profile; selections (variant choices, optional toggles, multi with
    presets/edited/custom); validation (required-single, limits, unknown
    presets); TTS model/voice fields with `list_voices` validation and
    .env precedence.
  - Composer consumes the active profile; voice plumbing into
    `remote_tts`/`config` (profile overrides env).
  - Exit: tests green; a second test profile (custom + edited units) composes
    and validates; app runs on the active profile.

- [ ] **PH3 — Prompt content + group skeleton rework** (spec WS3, [R2] now,
  [R4] gates sequencing; unit gap table from spec WS1)
  - Apply the unit gap table: new core categories (fillers, one-question,
    react-then-inform, barge-in, dead-ends, data-for-the-ear, stance policy,
    register structure, exemplars block), reworded abstract negatives,
    persona relationship/self-claim category.
  - Group skeleton + sequencing per [R4] findings; core/persona
    de-interleaved.
  - Exit: tests green (golden updated deliberately); default profile prompt
    reworked per research, not taste.

- [ ] **PH4 — Evaluation re-coupling to categories** (spec WS4, profile layer)
  - `behavioral_cases.yaml`: probes reference category ids with
    `primary`/`secondary` + `needs_history` declarations; hand-maintained
    `profile:` map deleted; harness reads composed categories from the
    active profile.
  - Judge question template interpolation per category; rollups per category;
    per-unit scoring removed by design.
  - Exit: behavioral suite runs end-to-end on the default profile with
    category rollups; no question generation yet (all probes resolve via
    template or fail loudly on `primary`).

- [ ] **PH5 — Question builder role** (spec WS4, [R5] gates rules)
  - New role in `evaluation/llm/`: generates judge questions for `primary`
    probes from the category's effective texts; builder rules module
    (length caps, history handling, single-judgment, output format).
  - Question store with per-entry `source_hash`; check-before-eval:
    bypass / create / single-entry regenerate.
  - Exit: changing one unit in the active profile regenerates only the
    affected category's questions; unchanged entries untouched (tested).

- [ ] **PH6 — Reports, docs, wiring** (spec WS4 rollups + repo docs)
  - Reports render user-created categories with generic lines; stage-2
    assessment flow over category keys; `evaluation/README.md` and
    `Bella/src/config/prompts.yaml` header docs updated; NOTES.md swept.
  - Exit: full suite green on default profile and on a deliberately varied
    test profile; docs describe the new model accurately.

## Practices

- Byte-pinned goldens are updated in the same commit as the deliberate
  change (existing contract, `prompts.yaml` header).
- Every phase ends green: `uv run pytest Bella/tests` (or repo suite command
  from Makefile) before the phase file's final brief.
- Deviations and discoveries go to `phases/NOTES.md` per dev-workflow
  conventions; phase-level (forward-looking) entries are mandatory reading
  when tasking the next phase.
- Hermes `dev` profile may be delegated task files (repo workflow mode);
  the orchestrator verifies acceptance criteria and runs the suite before a
  task counts as done.
