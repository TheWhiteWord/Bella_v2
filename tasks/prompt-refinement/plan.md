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

- [x] **PH1 — Catalog restructure** (spec WS2, research-independent) — done
  2026-12-18, suite green at 324 (golden byte-identical, untouched literal);
  see `phases/PH1-catalog-restructure.md` and NOTES.md.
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

- [x] **PH2 — Profile model** (spec WS1; [R3] landed) — done 2026-12-18,
  suite green at 360 (default profile composes byte-identically, golden
  untouched); see `phases/PH2-profile-model.md` and NOTES.md. Carried
  obligations: PH3 must flip scalar-selection tolerance to strict
  (NOTES PH2TSK1) and teach composer + selected_units the variant/optional
  kinds together; PH4/PH6 must wire validate_tts at evaluation start and
  make evaluation TTS rendering honor the profile voice (NOTES PH2 phase).
  - `Bella/src/config/profiles/<name>.yaml` schema + loader; one active
    profile; selections (variant choices, optional toggles, multi with
    presets/edited/custom); validation (required-single for
    identity/relationship, per-category limits + char budgets, unknown
    presets, mutually-exclusive same-category opposites = selection-time
    error per [R3] §5); TTS model/voice fields with `list_voices` validation
    and .env precedence (voice = profile field, never a persona unit).
  - Conflict warnings ([R3] §5): cross-category tension warning with
    suggested inline decision rule; conflict-load cap (~3 known oppositions
    -> choose a primary mode); never silently drop.
  - Composer consumes the active profile; voice plumbing into
    `remote_tts`/`config` (profile overrides env).
  - Exit: tests green; a second test profile (custom + edited units)
    composes and validates; app runs on the active profile.

- [ ] **PH3 — Prompt content + group skeleton rework** (spec WS3 + WS1 gap
  table; all research landed). UNBLOCKED after PH4/PH5 by design.
  - **Consolidation first ([R4] strongest finding):** target ~12-14
    distinct load-bearing instructions (ceiling ~16); the gap table is an
    EXCHANGE — merge overlapping units (spoken_form+data-for-the-ear;
    no_ai_preamble/show_dont_tell overlap; energy split then re-merged as
    react-then-inform + one-question) before adding new ones.
  - New/merged core categories per the spec gap table (fillers `optional`,
    one-question, react-then-inform, barge-in, dead-ends, stance policy,
    register structure, exemplars core block); reworded abstract negatives
    as positive observables; persona `relationship`, `delivery`,
    `boundaries`, `context` categories with preset texts per [R2]/[R3].
  - Six-block skeleton per spec WS3 (Identity / Stance & temperament /
    Voice & delivery / Engagement & length / Boundaries / 0-1-line
    calibration); hard-to-easy ordering within groups; groups split over
    ~6 rules; core/persona de-interleaved.
  - Stance-floor decision (spec open question 7) applied — default Option B
    (fixed one-line stance floor, preset dials intensity).
  - Carried obligations: flip scalar-selection tolerance to strict when
    variant/optional categories exist (NOTES PH2TSK1); composer +
    selected_units learn variant/optional kinds together (NOTES PH2).
  - Golden updated deliberately, in the same commit; a behavioral-suite run
    on the reworked prompt validates it (suite is category-agnostic since
    PH4).
  - Exit: tests green; the always-on prompt is within the 12-14 target or
    each excess rule is individually justified; suite probes the new
    categories.
  - Apply the unit gap table: new core categories (fillers, one-question,
    react-then-inform, barge-in, dead-ends, data-for-the-ear, stance policy,
    register structure), reworded abstract negatives, curated exemplar core
    block (3-4 short diverse exchanges per [R3] §2.1 P6).
  - New persona categories per [R3]: `relationship` (required-single with
    the self-claim boundary), `delivery`, `boundaries` (default 2 with
    decision rules), `context` (stable interests only); preset texts for all
    of them grounded in [R2]/[R3].
  - Group skeleton + sequencing per [R4] findings (persona-side order
    already fixed by [R3] §5.2: identity/relationship, boundaries,
    temperament, delivery, exemplars); core/persona de-interleaved.
  - Exit: tests green (golden updated deliberately); default profile prompt
    reworked per research, not taste.

- [x] **PH4 — Evaluation re-coupling to categories** (spec WS4) — done
  2026-12-18, suite green at 378; ran before [R4]-gated PH3 by design.
  Probes are category ids with primary/secondary/needs_history; the harness
  reads the active profile's composed categories (heard text); secondary
  probes use the template, primary probes raise the PH5 pointer; rollups
  per category (the pre-category results that had been archived under
  `evaluation/llm/results/behavioral-pre-categories/` were removed
  2026-12-18, together with their reports and the legacy
  answers_<name>.json side-file loading). Carried obligations
  for PH5: question store keys on composed category TEXTS (not profile
  name); three raises-wrapped run tests drop their wrappers (NOTES PH4).
  - `behavioral_cases.yaml`: probes reference category ids with
    `primary`/`secondary` + `needs_history` declarations; hand-maintained
    `profile:` map deleted; harness reads composed categories from the
    active profile.
  - Judge question template interpolation per category; rollups per category;
    per-unit scoring removed by design.
  - Exit: behavioral suite runs end-to-end on the default profile with
    category rollups; no question generation yet (all probes resolve via
    template or fail loudly on `primary`).

- [x] **PH5 — Question builder role** — done 2026-12-18, suite green at 420.
  Builder + validator prompts (v1), K=5 candidates with retry-merge and
  quarantine, deterministic+model validation, versioned append-only store
  keyed on composed texts, ensure_questions bypass/create/regenerate-only-
  affected, `--build-questions`, per-item judging with hard gates and N/A
  handling, 9-category calibration bank. Remaining non-test evidence: one
  LIVE `--build-questions` pass (store ships empty; commit the built sets
  as versioned artifacts) + borderline-item sanity skim of
  `question_examples.yaml`. Carried for PH6: validator-prompt-version gap
  (fold VALIDATOR_PROMPT_VERSION into input_hash or store field);
  thinly-covered category visibility in scores/HTML (NOTES).
  - New role in `evaluation/llm/`: generates 3-5 ATOMIC binary questions per
    category (not one bundled template question) from the category's
    effective texts; per-item context contract (reply-only default,
    declared history when the behavior needs it); machine-readable item
    schema with provenance; K-candidate generation + structural validation
    (reject/retry/quarantine, fail closed); N-sample consensus.
  - Question store: hybrid category+per-question input hashing; immutable
    versioned artifacts committed under `evaluation/llm/`; check-before-eval
    bypass / create / single-entry regenerate; shadow comparison before
    swap; builder/judge coupling recorded per run.
  - Item verdicts aggregate to category rollups (PH4's layer); hard
    constraints gated separately from soft qualities; N/A marked, never
    scored as failure.
  - Exit: changing one unit in the active profile regenerates only the
    affected category's questions; unchanged entries untouched (tested);
    validation rejects a deliberately bundled/vague question (tested).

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
- Delegation: implementation tasks go to Hermes `dev` profile or Mistral
  Vibe child agents (flash models: GLM 5.3 Flash, DeepSeek V 4.1 Flash),
  research to Hermes `researcher`. The worker's authority is always the TASK
  FILE (reading set: plan -> phase file -> task file -> NOTES.md); the
  orchestrator runs the suite, verifies acceptance criteria, and commits —
  a final brief is testimony, not proof.
