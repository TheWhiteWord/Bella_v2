# PH2 — Profile model

Spec: `tasks/prompt-refinement/spec.md` WS1 (persona definition model; the
[R3]-landed category table, conflict policy, voice coupling) + Prior-work
invariants. Plan: `tasks/prompt-refinement/plan.md` PH2. [R3] landed, so the
limits/budgets are settled; [R4] (group skeleton) is NOT needed for this
phase — no assembly or content changes here.

## Goal

Named persona profiles in `Bella/src/config/profiles/<name>.yaml`, exactly
one active, consumed by the composer: the active profile's selections drive
`effective_texts()` for persona categories, with load-time validation
(limits, budgets, unknown ids, custom-text spoken-form normalization) and
TTS voice/model plumbing (profile overrides `.env`). The shipped default
profile `bella.yaml` reproduces today's composition BYTE-IDENTICALLY — the
golden literal in `Bella/tests/test_prompt_config.py` does not move.

## Design decisions (pinned by the orchestrator; the implementer executes)

1. **New module** `Bella/src/llm/profile_manager.py` — `ProfileConfig`:
   loads every `profiles/*.yaml`, enforces exactly one `active: true`,
   validates selections against the catalog, exposes the active profile's
   selections. `PromptConfig` consumes it: persona-category expansion in
   `effective_texts()` consults the profile (the ONLY two profile-sensitive
   branches per NOTES: required-single -> selected preset/edited/custom
   instead of first preset; multi -> selected units in profile order instead
   of all presets). Core `fixed` categories ignore the profile entirely.
2. **Catalog metadata is data**: `limit`, `advise`, and per-category char
   budgets (`budget_units`, `budget_total` per the spec's [R3] table) are
   declared on the category in prompts.yaml and read by validation — never
   re-derived in code. [R3] budgets for the current categories: identity
   ~400–600 chars, qualities ≤200/unit, ≤800 total.
3. **Selection schema** (spec WS1): per category — `variant` (preset id),
   `optional` (in/out), `required-single` (`preset:` id, optionally with
   overridden `text:`, or `custom:` free text), `multi` (ordered list of
   the same entry forms). Absent selection = declared default (identity ->
   its only preset; qualities -> all presets in declared order) — an absent
   category is NOT an error ([R3]: optional ≠ neutral; defaults are
   declared).
4. **Validation, load-time, fail-loud** (NOTES hazards incorporated):
   catalog core/persona id collision = error; unknown category/preset id =
   error naming it; multi count over `limit` = error; over-budget = warning
   (budgets are advisories for the future UI); custom/edited text passes
   spoken-form normalization (markdown, lists, emoji, URLs, SSML tags are
   forbidden in persona text — [R3] guardrail: every token is spoken) —
   hard error listing the offending constructs.
5. **Conflict mechanism, minimal and data-driven**: presets may declare
   `opposes:` (same-category, mutually exclusive — selecting both =
   selection-time error per [R3] §5). A `warnings()` API on ProfileConfig
   reports cross-category tension warnings; the tensions data ships EMPTY
   until PH3 designs the full category set (nothing to warn about yet).
6. **Voice** (spec WS1 voice coupling, [R3] §6): profile fields
   `tts: {model: null, voice: null}`; null = keep `.env` default
   (never bundled with a persona, independently changeable). Wiring:
   `main.py::init_tts_engine` passes the active profile's model/voice (when
   set) to `RemoteTTS(...)`, which already falls back to `.env`. Validation
   against the endpoint's `GET /v1/audio/voices` is ASYNC and therefore NOT
   part of profile load: an `await profile.validate_tts()` helper runs at
   app startup (eager, after endpoint checks) and at evaluation start;
   failure lists the available voices (same message shape `RemoteTTS`
   already uses).

## Tasks (one at a time)

- [ ] **PH2TSK1 — profile model + composer wiring** (see
  `task/PH2TSK1-profile-model.md`)
- [ ] **PH2TSK2 — TTS voice plumbing** (see `task/PH2TSK2-tts-voice.md`;
  tasked only after TSK1 is green and verified)

## Exit criteria

- `make test` green; golden byte-identical (literal untouched).
- Default profile `bella.yaml` composes byte-identically to PH1's output.
- A test profile with edited preset + custom unit + reordered multi
  selection composes and validates; validation errors are loud and named.
- App runs on the active profile; profile TTS fields override `.env` when
  set and are validated against the endpoint's voice list at startup.
- Final briefs appended; discoveries filed in NOTES.md.
