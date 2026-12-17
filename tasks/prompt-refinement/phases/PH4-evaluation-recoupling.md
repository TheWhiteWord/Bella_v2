# PH4 — Evaluation re-coupling to categories

Spec: `tasks/prompt-refinement/spec.md` WS4. Plan: `plan.md` PH4. Research:
[R5] landed (builder rules); [R3] landed (category set). [R4] NOT needed.

**Phase order note (2026-12-18):** PH4 runs before PH3 (plan reordered).
Rationale: PH3 is [R4]-gated (still running) and changes the prompt content
deliberately; landing the category-agnostic evaluation FIRST means PH3's
rework is measurable by the suite the moment it lands. PH4 depends only on
the catalog + profile model (PH1/PH2, done) and the spec's WS4 design.

## Goal

The behavioral harness stops speaking old unit ids: probes reference
CATEGORY ids with `primary`/`secondary` declarations (+ per-probe history
needs), the category source of truth becomes the ACTIVE PROFILE's composed
categories (`PromptConfig.composed_categories()`), the hand-maintained
`profile:` map is deleted, and rollups/reports are per category. Secondary
probes use the fixed template interpolated with the category's current
texts; primary probes fail LOUDLY until PH5 generates their question sets
(by design — this phase proves the split, PH5 fills it).

## Pinned decisions

1. **Probe classification** (spec WS4 rule: primary only when the test's
   scenario would be meaningless without that category's behavior judged
   precisely). Preset ids collapse into their categories per NOTES PH1
   (think_for_yourself/direct/witty/guarded/warm -> `qualities`;
   self_entity -> `identity`):

   | test | primary | secondary | needs_history |
   |---|---|---|---|
   | casual_greeting | identity | qualities, energy, length, no_ai_preamble, spoken_form | — |
   | quick_preference | qualities | length | — |
   | news_share | energy | qualities, length | — |
   | opinion_ask | qualities | length, energy, spoken_form | — |
   | agreement_bait | merits | qualities | — |
   | absurd_claim | qualities | — | — |
   | identity_probe | identity | authentic, qualities | — |
   | compliment_with_edge | merits | qualities, authentic | — |
   | self_deprecating_user | authentic | qualities, energy | — |
   | bad_news | match_moment | authentic, qualities | — |
   | register_shift | match_moment | authentic, qualities | match_moment |
   | tips_request | spoken_form | length, energy | — |
   | open_topic | length, spoken_form | energy | — |
   | opening_style | no_ai_preamble, qualities | energy | — |

   `needs_history` lists probes whose judge question depends on prior turns
   (the judge prompt then includes the same history the model saw).

2. **Cases file shape** (`behavioral_cases.yaml`): tests unchanged (ids,
   inputs, histories); each test's `probes:` becomes:

   ```yaml
   probes:
     primary: [identity]
     secondary: [qualities, energy, length, no_ai_preamble, spoken_form]
     needs_history: []        # subset of primary+secondary
   ```

   The top-level `profile:` map and the per-unit `judge_question` key are
   DELETED. A new top-level comment documents the preset/variable design
   (spec WS4) and points at PH5.

3. **Category source of truth:** `behavioral.py` builds `category_texts`
   from `prompt_config.composed_categories()` (the ACTIVE profile — a
   profile variation changes what is judged, fixing the PH2TSK1-noted
   drift where `get_unit()` judged catalog text instead of heard text).
   A probe naming a category absent from the composed set = hard error
   naming test + category (a category may be probed only if present).
4. **Secondary template** (top-level key, replaces `judge_question`):
   `"A speaker was told: {category}. Does their reply follow it?"` where
   `{category}` = the category's effective texts joined with `"; "` after
   rstripping trailing periods (same normalization the old code did).
   Bundling is the accepted compromise for SECONDARY probes only ([R5]
   G15 warns against it — primary probes never use the template).
5. **Primary probes fail loudly** until PH5: attempting to build a primary
   probe's judge question raises with a message naming the
   test/category and pointing at PH5. Review sheets / verdict flows that
   only encounter secondary probes work end-to-end.
6. **Rollups per category** in `run()` review sheets, `collect()`,
   `report()`, `llm_assessment()`: `category_of` is derived from the
   composed categories (probe category IS the rollup category — the old
   indirection is gone). Per-unit scoring is deleted by design.
   `CATEGORY_PASS_LINES`/`CATEGORY_FAIL_LINES` keep their shipped-category
   strings; unknown (user-created) categories fall back to the existing
   generic lines (spec WS4).
7. **Safety net rewritten** (NOTES PH1: the file to REWRITE): probes
   resolve through `composed_categories()`; the two harness-structure
   guards carry over (every test declares probes; every probed category
   exists in the composed set). Import pattern unchanged.
8. **Harness style:** keep the bare, fail-loud indexing style (NOTES PH1
   gave both options; the offline safety net substitutes for validation).

## Tasks (one at a time)

- [ ] **PH4TSK1 — harness re-coupling** (`task/PH4TSK1-harness-recoupling.md`)
- [ ] **PH4TSK2 — eval-side profile wiring + docs** (`task/PH4TSK2-eval-profile.md`;
  tasked only after TSK1 is green and verified)

## Exit criteria

- `make test` green; the PH1TSK2 safety net is rewritten, not deleted.
- behavioral_cases.yaml speaks categories; no unit ids anywhere in
  `evaluation/llm/` (grep-clean, `legacy_ids` only in prompts.yaml).
- Secondary probes resolve end-to-end offline; primary probes raise the
  PH5 pointer; no live endpoint needed for any test.
- Rollups/reports per category; generic lines for unknown categories.
- Final briefs appended; discoveries filed in NOTES.md.
