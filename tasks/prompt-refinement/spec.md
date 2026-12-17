# Spec: prompt rework — user-definable persona profiles, prompt restructure, category-agnostic evaluation

Status: DRAFT v2. Research landed: `research/voice-first-prompting.md` [R1],
`research/human-like-written-conversation.md` [R2],
`research/persona-definition-taxonomy.md` [R3] (2026-12-17). Research in
flight (delegated to Hermes researcher): `research/prompt-structure-and-sequencing.md`
[R4], `research/eval-question-generation.md` [R5]. Sections marked
**[R4/R5 — pending]** are provisional until those land; everything else is
grounded in landed research.

Branch: `dev/prompt-refinement`.

## Prior work on this branch (superseded structure, carried decisions)

Phase 0 (commit b91dce2, spec of the same name in history) classified units
into a `prompt.tiers` metadata block: core = conversational fundamentals,
persona = user-selectable dials. That structure is superseded by this spec's
catalog (WS2 removes `tiers:`); the decisions settled with the user on
2026-12-17 carry over unchanged and are reflected in the tier column of the
gap table:

- `self_entity` kept whole as the persona anchor (no split at that time; the
  relationship/self-claim split below is the research-driven successor);
- `authentic`, `match_moment`, `merits` are CORE (AI-tell fixes and
  conversation quality, not personality) — `match_moment`'s Bella-specific
  wording ("banter gets your wit") stays a flagged rewording candidate;
- text-level changes are proposed from research findings before being
  applied (that instruction is honored by PH3).

## Problem

Three problems, one root cause: the persona prompt is a flat, fixed artifact.

1. **No user-facing structure.** `Bella/src/config/prompts.yaml` holds 19
   instruction units (13 core, 6 persona) in one flat `units:` map, plus a
   `tiers:` metadata block the loader ignores. There is no way for a user to
   define WHO their companion is: no selection model, no presets, no custom
   text, no per-category limits. The "persona" is hardwired to Bella.
2. **Evaluation is unit-id-coupled.** The behavioral harness
   (`evaluation/llm/behavioral.py`, cases in `behavioral_cases.yaml`) judges
   replies per UNIT id against that unit's exact text, with hand-written tests
   probing unit ids. The moment a user swaps a unit variant or writes custom
   text, ids and judge questions go stale: the harness can only evaluate the
   one shipped prompt.
3. **Core and persona are structurally entangled.** Units that make ANY voice
   chatbot sound natural and units that make THIS companion who she is sit in
   the same map, and the group structure ("Personality / Dialogue style /
   Judgment / Boundaries") mixes both tiers inside groups.

## Goal

Rework the prompt into a **persona definition model** — the backbone a future
settings UI plugs into — and rebuild the behavioral evaluation so it stays
valid for ANY persona variation a user creates.

Scope decisions already made with the user (2026-12-17):
- **Data model + composer only.** No UI in this task; a UI consumes the model
  later.
- **Named profiles, one active.** A profile selects unit variants, custom text,
  and the TTS voice (validated against the voices the selected TTS model
  actually exposes — `src/inference/config.py::list_voices` already exists).
- **Behavioral suite only** gets the evaluation rework. Mechanics probes are
  pipeline-level and stay preset.

## Non-goals

- No settings UI (later task).
- No change to the TTS/STT/turn-taking pipeline; the profile's voice selection
  only feeds the existing `voice` parameter path.
- No new unit CONTENT beyond what the landed research justifies — this task
  builds the structure; wording changes ride the same structure.
- No auto-verdicts change: the evaluation stages (human sheet, Jev, LLM
  assessor, stage-2 review) keep their current roles and answer formats.

## Current behavior (verified against code)

- `PromptConfig.get_system_prompt()` (`Bella/src/llm/config_manager.py`)
  assembles blocks from `prompt:assembly:`: an `intro:` line, then titled
  groups with `- ` bullets, joined by blank lines, trailing `\n`.
- `PromptConfig.get_unit(unit_id)` exposes unit text to the evaluator.
- The assembled system prompt is byte-pinned by `Bella/tests/test_prompt_config.py`
  (golden literal).
- Behavioral evaluation: per test, `probes:` list of unit ids; judge question
  is the fixed template `judge_question` with the unit text interpolated;
  verdicts roll up per unit and per CATEGORY (categories live in
  `behavioral_cases.yaml:profile:`, a parallel hand-maintained map).
- Category pass/fail lines (`CATEGORY_PASS_LINES`) are static strings per
  category name.
- Chat history is role-labeled turns (commit 1f7fa6b); mechanics cases replay
  exact histories with `stops`/`human_like` probes and are persona-agnostic.

## Core invariants (the design contract)

These hold regardless of how research refines the details:

1. **The CATEGORY is the stable id.** Every unit entry — core or persona,
   preset, preset-customized, or fully custom — is identified by the category
   it belongs to, never by the variant chosen. Variant ids (`witty`,
   `balanced`, ...) exist ONLY inside the catalog and the profile selection;
   the assembled prompt, the evaluation probes, the judge questions, and the
   reports reference category ids. This is what makes evaluation applicable to
   any user variation.
2. **Core is always baked in.** Core categories are always present in every
   composed prompt. A core category is one of: `fixed` (single text, not
   selectable), `variant` (one of N curated presets, always present — the user
   picks WHICH), `optional` (default in or out, user toggles). No core
   category can be removed entirely.
3. **Persona is composed.** Persona categories are `required` (e.g. identity —
   the companion must have one) or `additional` (0..limit). Each has an advised
   count (e.g. personality qualities: advised 3, limit 5) carried as metadata
   for the future UI; the composer enforces the limit, advises on the count.
4. **Presets, customized presets, custom.** In every persona category the user
   can (a) select curated presets as-is, (b) edit a preset's text, or (c)
   write a fully custom unit. All three are equal at composition time; the id
   is still the category.
5. **The composer is deterministic.** Same catalog + same profile →
   byte-identical prompt. Goldens stay possible per profile.
6. **Evaluation is profile-driven.** Given the active profile, the harness
   knows which categories exist and their effective texts; it never assumes
   specific variants. It distinguishes PRESET tests (fixed scripted inputs with
   descriptive ids — they probe categories, so they never go stale) from
   VARIABLE judge questions (generated per category from the current prompt
   content, stored, and invalidated per-category on change).

## Proposed design

### WS1 — Persona definition model (data model, no UI)

**Catalog** (`Bella/src/config/prompts.yaml`, restructured — see WS2): declares
categories, their tier (`core`/`persona`), membership kind, limits, and preset
texts. Categories are the single source of truth for ids.

Category membership kinds:

| kind | tier example | semantics |
|---|---|---|
| `fixed` | spoken_form (core) | one text, always on, not selectable |
| `variant` | length (core) | one of N presets, always present |
| `optional` | fillers (core, [R1] gap) | in/out toggle, default declared |
| `required-single` | identity (persona) | exactly one unit, from presets or custom |
| `multi` | qualities (persona) | 0..limit units from presets/edited/custom |

**Profile** (`Bella/src/config/profiles/<name>.yaml`): named persona
definition. One profile is `active`.

```yaml
name: bella
active: true
tts:
  model: null        # null = keep .env default
  voice: null        # null = keep .env default; validated against
                     # list_voices(tts_model) when set
selections:
  length: balanced            # core variant choice
  fillers: in                 # core optional toggle
  identity:                   # required-single persona
    preset: bella_self        # or custom: "..."
  qualities:                  # multi persona
    - preset: witty
    - preset: warm
      text: "..."             # edited preset (same id semantics)
    - custom: "..."           # fully custom unit
```

**Composer** (`config_manager.py`, extended): resolves catalog + active
profile → the effective prompt (per-category effective text(s)) → assembled
system prompt via the group skeleton (WS3). Validation at load time:

- every `required-single` persona category has exactly one unit;
- per-category limits respected (multi);
- unknown preset ids rejected;
- `tts.voice` (when set) must be in `list_voices(tts.model or env default)` —
  fail with the available list, as `remote_tts` already does for the env voice.

Precedence: profile values override `.env` defaults; nothing else in the
inference stack changes. Per [R3] §6: voice is a validated, independently
changeable profile field — never a persona category, never a required bundle;
a preset may RECOMMEND a voice but must not attach one. Voice settings that
matter for delivery (rate/pitch) are engine parameters, not prompt prose
([R1] §10: prompt-level pace does not reliably change TTS rate).

**Conflict handling** — per [R3] §5 (landed): warn, don't block, and never
silently drop a selected unit (a hidden edit would be invisible to the
evaluation). Three kinds, three treatments:

- **Same-category opposites** (shy vs. confident): a design error — opposites
  are mutually exclusive presets or sliders in the same category, and
  selecting both is a selection-time validation error, not a runtime warning.
- **Cross-category tensions** (direct vs. warm, witty vs. guarded): often the
  point — allowed, but the affected units should carry an inline decision
  rule ("when they're right, concede the kernel, then part ways"); a bare
  adjective without the rule draws a warning with a suggested condition.
- **Exclusive constraints in custom text**: cheap heuristic + LLM check at
  save; show both texts, ask which wins.

Order is a tiebreaker, not the mechanism ([R3]: first-position bias is
partial, ~30% of conflicting pairs satisfy neither). Precedence that matters
is encoded in unit text. If more than ~3 known oppositions are selected, the
user must choose a primary mode rather than letting the model arbitrate five
conflicts at once. The composer previews the effective text so the user sees
collisions (future-UI concern, but the composer API must expose the
capability).

**Unit gap analysis — verified against [R1]/[R2]** (categories to add beyond
the current 19 units; placement per invariants):

| gap | source | proposed tier/kind | note |
|---|---|---|---|
| fillers/disfluencies, small deliberate dose | [R1] #5 | core `optional`, default out | ban vs free-for-all both wrong |
| backchannel/listener-cue policy | [R1] #6 | core `optional`, default out | needs turn-taking stack support first — flag as blocked-on-pipeline |
| one question at a time, at the end, then stop | [R1] #7 | core `fixed` | replaces vague "ask back" part of `energy` |
| react-then-inform sequencing | [R1] #8 | core `fixed` | refines `energy` |
| barge-in: stop, listen, don't finish | [R1] #9 | core `fixed` | prompt side only; enforcement stays in code |
| pacing/prosody in words, not tags | [R1] #10 | core `optional`, default out | [R1] warns literal tags get read |
| data written for the ear (numbers, dates, names) | [R1] #1 | core `fixed` | extend `spoken_form` |
| dead ends: named fallback, one concrete next step | [R1] #11 | core `fixed` | companion scope, not task-flow scope |
| stance policy: concede the true kernel, part ways once, plainly | [R2] #1 | core `fixed` | refines `merits` |
| warmth calibrated to stakes, not constant | [R2] #2 | core `fixed` (behavior) vs persona (tone preset) | split current `warm` |
| positive phrasing for abstract negatives (`authentic`, `no_ai_preamble`) | [R2] #3 | rewording of existing core units | concrete bans stay |
| 3-5 short exemplars in an `<examples>` block | [R2] #4 | core block in the skeleton | refresh cadence noted in plan |
| structural register rules (sentence rhythm, no stock transitions) | [R2] #5 | core `fixed` | structure not word-bans |
| relationship + self-claim boundary (peer, not fake human) | [R2] #7 | persona, `required-single` next to identity | |
| re-anchoring for long sessions | [R2] #6 | composition-layer concern (app), not a unit | seam only; flagged for roadmap |

**Persona category set** — per [R3] §2 (landed; seven persona categories
P1–P7, the last optional and low-default; product practice converges on these
clusters while disagreeing on slicing — the exact set is [R3]'s synthesis,
calibrated to convergent practice, the instruction-count evidence, and an
8B-class local model, with the low end of every range chosen deliberately):

| category | kind | required | advised / hard limit | budget |
|---|---|---|---|---|
| `identity` — who she is; includes the "what she is not" clause | required-single | yes | 1 / 1 | ~400–600 chars |
| `relationship` — friend/peer stance + self-claim boundary (no body, no volunteered AI disclaimers) | required-single | yes | 1 / 1 | ~200–400 chars |
| `qualities` — temperament (warm, direct, witty...); disposition, not delivery | multi | no (default 3 shipped presets) | 3 / 5 units, ≤200 chars each, ≤800 total |
| `delivery` — voice style as sound (pace, register, humor density); distinct from temperament | multi | no | 1 / 3 units, ≤150 chars each, ≤400 total |
| `boundaries` — non-negotiables, error-handling, decision rules for when traits pull against each other | multi | no (default 2) | 2 / 5 units, ≤600 chars total |
| `exemplars` — 2–4 exchange dialogue samples across registers; curated core block by default, user examples capped at 2–3 and placed after trait text | multi | no (core block shipped) | 3 / 5 units, ≤1,200 chars total |
| `context` — stable interests/preferences only; mutable facts belong to memory, not persona | multi | no (default 0) | 0–2 advised / 5 hard |

Evidence anchors: trait bundles max 5 (Big Five/HEXACO convention, PersonaLLM,
PsyPlay), 3 advised (coherence; trait combinations matter more than extremes);
instruction-following degrades non-linearly (IFScale, PromptScale,
StackCollapse); the say-do gap — persona text moves self-description far more
than behavior, so behavior-critical properties go in exemplars, decision
rules, and code, not adjectives ([R3] §3, IdeaFields, PersonaLLM). Formatting/
emoji/SSML/"don't sound like AI" are NEVER persona categories — they are core
spoken-form rules; custom persona text passes through spoken-form
normalization (strip/forbid markdown, lists, emoji, URLs, SSML tags) because
every token is spoken.

Omitted dimensions are not neutral ([R3] §4.2: an omitted persona dimension
gets filled by the model's prior, usually socially-desirable) — every
optional category ships with a declared default, and a user who deselects
everything still gets the required identity + relationship + declared
defaults, never an undefined hole.

### WS2 — `prompts.yaml` restructure

Clear separation, top to bottom:

```
prompt:
  core:            # core categories, by kind, with texts/presets
  persona:         # persona categories, with limits + presets
  assembly:        # the group skeleton (WS3): references category ids ONLY
```

- The flat `units:` map and the ignored `tiers:` block are gone; tier lives on
  each category.
- `get_unit(unit_id)` is replaced by `effective_texts(category_id) -> list[str]`
  (the profile-resolved texts a category currently contributes) and
  `composed_categories() -> ordered [(category, [texts])]` for the evaluator.
- The shipped default profile reproduces the current Bella prompt semantics
  (reworded per the gap table) — the golden in `test_prompt_config.py` is
  updated deliberately, in the same commit, as the file header already
  mandates.

### WS3 — Group design and sequencing

**[R4 — pending]** supplies the skeleton evidence (section ordering, header
effects, density limits for small models, in-group ordering). Working
hypotheses to confirm or overturn:

- identity/relationship intro first; hard output constraints early and
  re-anchored near the end (R2 already: reminder near end in long prompts);
- groups organized so core and persona do not interleave (fixes problem 3);
- every group is a category or an explicit set of categories — no anonymous
  bullet soup; sequencing is data (the skeleton), not code.

### WS4 — Category-agnostic behavioral evaluation

**Profile layer.** `behavioral_cases.yaml` loses its hand-maintained
`profile:` unit→category map; the harness reads the ACTIVE profile's composed
categories from the composer (invariant 1/6).

**Tests.** Hand-written inputs stay preset with descriptive ids
(`casual_greeting`, `agreement_bait`, ...). Each test probes CATEGORY ids.
Each probe is declared:

- `primary`: this input exists to make THIS category load-bearing; its judge
  question must reflect the category's current texts → VARIABLE question
  (generated, see below).
- `secondary`: a side-check while the input does something else → the fixed
  template question (`"A speaker was told: {category text}. Does their reply
  follow it?"`) suffices, interpolated with current texts at runtime — no
  generation, no staleness.

Classification rule: a probe is `primary` only when the test's scenario would
be meaningless without that category's behavior being judged precisely;
`secondary` otherwise. Most current tests stay preset-with-template; the
`primary` set is deliberately small.

**Variable questions — the question-builder role.** A new evaluator-set role
(same `models.json` registry, pinned low temperature) that, per category (and
per test where the probe is `primary`), generates a judge question from the
category's effective texts in the current prompt. Storage: a generated
question store under `evaluation/llm/` keyed by category id (+ test id where
test-specific), each entry carrying:

```yaml
- category: qualities
  test: agreement_bait        # or null: category-general question
  source_hash: <sha256 of the category's effective texts fed to the builder>
  question: "..."
  generator: Qwen3_8B
  generated_at: ...
```

**Check-before-eval procedure** (the bypass/create/regenerate step):

1. Before a run, compute the current `source_hash` per probed category.
2. Stored entry exists and hash matches → bypass (reuse as-is).
3. No entry → generate, store.
4. Hash differs → regenerate ONLY that entry (single-category invalidation;
   unaffected entries untouched, provenance preserved).

**Builder rules** — **[R5 — pending]** for the evidence; working set to
confirm: questions must be answerable yes/no from the reply alone (or reply +
declared history when the probed behavior is history-dependent — the probe
declaration carries `needs_history: true` and the judge prompt then includes
the same history the model saw); no questions that invite unreasonably long
answers; one judgment per question (no double-barreled); behaviorally anchored
phrasing over trait-echo phrasing (the say-do gap, [R3] §3: judge what the
reply DOES, not what it claims to be); deterministic output format (the
generated question is a string, not a rubric blob). Mitigations for
builder/evaluator same-model self-preference — **[R5 — pending]**.

**Rollups and reports.** Rollups are per category (the current per-unit raw
scores become per-category-with-N-effective-units; unit-level detail is gone
by design — category is the judgeable granularity). Static
`CATEGORY_PASS_LINES` remain default strings for shipped categories; generated
stage-2 assessments continue to override them; unknown (user-created)
categories get the generic pass/fail lines.

Mechanics suite: unchanged (preset probes, persona-agnostic). Its ids remain
descriptive per its own design.

## Open questions (to settle before/while tasking phases)

1. ~~Final persona category set + per-category limits~~ — answered by [R3]
   (see the WS1 table); the shipped preset texts for the new categories
   (`relationship`, `delivery`, `boundaries`, `exemplars`, `context`) are
   written in PH3, grounded in [R2]/[R3].
2. Group skeleton and sequencing — blocked on [R4] ([R3] §5.2 already fixes
   the persona-side order: identity/relationship first, then boundaries,
   then temperament, then delivery, then exemplars).
3. Builder rules detail + self-preference mitigations — blocked on [R5].
4. Does any preset test need a generated INPUT (not just question) when a
   user's variation removes the behavior the test baits? Working answer: no —
   tests probe categories, which always exist when probed; revisit if R5
   says otherwise. [R3] §4.3's "try it" probe (short scripted exchange
   against the active profile, per-category report) is noted as a possible
   future complement to the behavioral suite, not part of this rework.
5. Where the generated question store lives and whether it is committed
   (proposed: committed under `evaluation/llm/`, so runs are reproducible
   without regenerating).
6. Voice listing is async (endpoint call) while profile load is sync —
   composer validates voice lazily (at first TTS use) vs eagerly at eval/run
   start. Propose: eager at evaluation start, lazy in the app loop.
