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

### PH2TSK1 — profile model + composer wiring (implemented 2026-12-18)

- Executed per the pinned decisions; suite green at **350 passed, 3
  deselected** (324 baseline + 26 new). Byte-identity: the golden test
  passes with the literal untouched; the default composition now runs
  through the profile path (`PromptConfig()` -> active `bella.yaml` ->
  catalog defaults).
- Interpretation calls (reasoning in the task file's final brief; all
  pinned by tests): scalar-shaped selections tolerated on core/unknown
  categories, errors on persona categories and for dict/list shapes on
  core/unknown; only the ACTIVE profile is validated; under-advise multi
  selection warns (spec invariant 3); duplicate preset in multi errors;
  only identity's 600-char upper budget is declared/enforced.
- Beyond the directives, in scope: `get_unit()` now normalizes
  mapping-form presets (`{text, opposes}` -> text) so future `opposes:`
  metadata on real presets cannot leak dicts to the harness;
  `ProfileConfig.tts()` accessor added for PH2TSK2; budgets/advise are
  checked over EFFECTIVE units (defaults materialized), so an
  over-limit/over-budget default composition fails at load too.

### PH2TSK1 — orchestrator verification (2026-12-18)

- Suite re-run by orchestrator: 350 passed, 3 deselected; golden literal
  byte-identical (verified against HEAD programmatically).
- Accepted interpretation call (1) — scalar selections tolerated on
  categories absent from the catalog, errors on persona categories: it
  reconciles the spec's own WS1 profile example (which references PH3
  categories) with fail-loud validation.
- **PH3 obligation (from this acceptance):** when variant/optional core
  categories are added, scalar-selection tolerance must be REVERSED to a
  strict rule — a scalar selection naming an unknown category id becomes an
  error (today a typo like `lengthh: balanced` is silently tolerated; once
  `length` exists, that must fail). The PH3 task file must include flipping
  `test_scalar_selections_for_absent_kinds_are_tolerated` to the strict
  behavior and updating the spec's profile example accordingly.

### PH2TSK2 — TTS voice plumbing (implemented 2026-12-18)

- Executed per directives; suite green at **360 passed, 3 deselected**
  (350 baseline + 10 new). `validate_tts()` no-ops on null voice (no
  endpoint call), queries `config.list_voices` with the profile model
  or the `.env` default, and raises with RemoteTTS's exact message
  shape on an absent voice. `init_tts_engine` passes `model=`/`voice=`
  only when set; `main_interaction_loop` constructs `ProfileConfig()`
  once, eagerly, so a broken profile fails startup.
- Interpretation calls (task-file brief has the reasoning): no-op is
  keyed on the VOICE being null (model-only makes no call); an empty
  voice list is tolerated, mirroring `RemoteTTS.check()`'s nicety
  semantics; `ProfileConfigError` carries the RemoteTTS-shaped message.
- **Redundancy, intentional:** `RemoteTTS.check()` (called in
  `validate_endpoints`) already validates the profile-passed model/voice
  because the engine carries the overrides — `profile.validate_tts()`
  is a second, profile-centric check with a profile-attributed error.
  Defense in depth, not duplication to remove.

### PH2 (phase-level, forward-looking)

For PH2TSK2 (TTS plumbing), PH3 (content rework), and PH4 (eval
re-coupling):

- **For PH2TSK2:** `ProfileConfig.tts()` returns the profile's
  `tts` mapping (`{model, voice}`, None values = keep .env defaults);
  `PromptConfig.profile` is the live `ProfileConfig`. The async
  `validate_tts()` helper is NOT implemented in TSK1 (it needs the
  endpoint's voice list) — TSK2 adds it on ProfileConfig or alongside.
  The wired seam: `main.py::init_tts_engine` should pass
  `profile.tts()` model/voice when set; `RemoteTTS` already falls back
  to .env.
- **For PH3:** scalar (variant/optional-shaped) selections are stored
  raw and ignored; when PH3 adds `variant`/`optional` kinds to the
  catalog, BOTH the composer's `effective_texts()` (still raises
  loudly on those kinds) AND `ProfileConfig.selected_units()` (also
  raises for non-persona kinds) must learn their expansion, and the
  validation tolerance rule must narrow (a scalar against a
  variant/optional category becomes meaningful instead of ignored).
  Mapping-form presets (`{text, opposes}`) are already supported
  everywhere texts are read (`_preset_data`, `get_unit`). `TENSIONS`
  ships empty — populate it and wire it into `warnings()` when the
  category set is final.
- **For PH4 (important):** `get_unit()` is CATALOG-backed, not
  profile-backed — once a profile edits persona text, the harness
  judges replies against the catalog's preset text, NOT the text the
  model actually heard. The PH1 safety net
  (tests/llm/test_eval_unit_resolution.py) pins catalog text, so it
  still passes — but the drift it guards is now reachable in the app
  path (it was impossible pre-PH2). This is exactly the PH4
  re-coupling; nothing to fix in PH2.
- **Only the active profile is validated at load.** A broken draft
  profile in the directory is inert; activating it (or fixing the
  active one) fails at the next `PromptConfig()` construction. PH3's
  profile consumers (UI, eval) should construct eagerly to surface
  errors where they belong.

Additional findings from TSK2:

- **The evaluation-side `validate_tts()` call is NOT wired yet** (PH2
  constraints forbid touching `evaluation/`). Phase decision 6 says it
  runs "at app startup and at evaluation start" — the PH4 (or PH6)
  task author must add `await ProfileConfig().validate_tts()` at the
  evaluation entry point, and evaluation TTS rendering must honor the
  active profile's model/voice (Jev hears the persona the user hears —
  judging TTS-rendered replies through the `.env` default voice while
  the app speaks the profile voice would skew judgments).
- **`main_interaction_loop` now owns the eager `ProfileConfig()`
  construction.** Any future app-level test that mocks the profile
  should target the `main_module.ProfileConfig` attribute; the loop
  constructs the real one at startup. Tests for `init_tts_engine` /
  `validate_endpoints` pass the profile explicitly (see
  `Bella/tests/inference/test_profile_tts.py` for the mock patterns).
- **PH2 exit criteria are now all met** (default profile composes
  byte-identically; a varied test profile composes and validates; app
  runs on the active profile with validated TTS overrides; suite green
  at 360). PH2 is ready for the phase-level final brief and PH3 tasking.

### PH4TSK1 — behavioral harness re-coupling (implemented 2026-12-18)

- Executed per the pinned decisions; suite green at **372 passed, 3
  deselected** (360 baseline − 4 old safety-net tests + 6 rewritten + 10
  new). Probes speak category ids against the ACTIVE PROFILE's composed
  categories; the profile map and judge_question are deleted;
  secondary probes use the `secondary_template` ("; "-joined texts,
  periods rstripped); primary probes raise the PH5 pointer; rollups are
  per category with per-unit scoring deleted (scores.json loses
  `by_unit`; assessment.json `unit_notes` -> `category_notes`; the
  report's Unit-scores section is gone).
- This closes the PH2TSK1-noted drift: probing now reads HEARD text
  (the profile's effective texts), not catalog preset text.
- Interpretation calls (all pinned by tests, reasoning in the task
  brief): "present" = composed with >=1 effective text (a multi
  category selected to zero units errors at case-load); primary/
  secondary disjointness validated; needs_history declared+validated
  but consumed only by PH5; the collect/report smoke test is an
  in-scope addition covering the heavily reworked rollup flows.
- Grep note for verification: core CATEGORY ids are byte-identical to
  legacy core unit ids BY DESIGN (PH1 decision 1) — grep for unit ids
  hits category references; the meaningful grep targets are the six
  persona unit ids, which are gone from evaluation/llm/.

### PH4 (phase-level, forward-looking)

For PH4TSK2 (eval-side profile wiring) and PH5 (question builder):

- **For PH5 — the exact seams:** `judge_question()` in behavioral.py is
  THE single question-build point for template flows (review sheet,
  jev stage); `_llm_verdicts` has its own stage-1 prompt builder but
  shares the `_PRIMARY_NOT_BUILT` gate message. PH5 replaces the raise
  with question-store lookups per (category, effective-texts hash).
  `needs_history` is declared per probe and validated (subset of
  primary+secondary) but NOT consumed by current flows — the builder
  must include the same history the model saw for those probes.
  Category texts for generation come from `composed_categories()`
  (insertion-ordered dict, already validated non-empty per probed
  category at case-load).
- **For PH5 — bundle-vs-split:** secondary template probes bundle a
  category's texts ("; "-joined) — the accepted compromise per
  decision 4; primary probes must never bundle ([R5] G15). The
  `qualities` category currently composes 5 texts; a primary
  qualities question generated from all 5 texts bundled would be the
  exact anti-pattern the primary/secondary split exists to avoid.
- **For PH4TSK2:** the PH2 obligation stands — `await
  ProfileConfig().validate_tts()` at the evaluation entry point, and
  `_tts_render` in behavioral.py must honor the active profile's
  tts.model/voice (it currently reads `.env` via app_config). Jev must
  hear the persona the user hears.
- **Stored results migration:** old `results/behavioral/*/` artifacts
  (replies.json, review.md, answers.json, scores.json,
  assessment.json) speak OLD unit ids. `report()`/`collect()` parse
  them as "categories" silently — identity-mapping core ids make most
  old data partially readable, but persona keys are stale. Archive the
  old result dirs before the first live run of the re-coupled suite.
- **PH6 sweep candidates:** `get_unit()` + `legacy_ids` are now
  app-layer-only (nothing in evaluation/ calls them; PH1 phase exit
  said the shim is "removed in PH4" — this task removed the CALLS, the
  deletion of the shim itself touches app code and the golden-era
  tests, so it belongs to the PH6 docs/wiring sweep together with the
  prompts.yaml header rewrite).

### PH4TSK2 — evaluation-side profile wiring (implemented 2026-12-18)

- Executed per directives; suite green at **378 passed, 3 deselected**
  (372 baseline + 6 new). The PH2TSK2/PH4 phase-level obligation is
  closed: `run()` awaits `profile.validate_tts()` before any generation
  when `--first-stage jev` is selected (the only TTS-rendering stage),
  `_tts_render` uses the active profile's tts.model/voice (None keeps
  .env), and the profile name is recorded in replies.json + the review
  sheet header + the run-start print.
- README behavioral section rewritten to the category/profile model;
  two stale inaccuracies fixed while there (stage 2 writes
  `assessment.json`, not `assessment_<stage1>.json`; stage-1 llm makes
  one call per reply x probed category, not one call covering all).
- Interpretation calls (task brief has the reasoning): validate_tts
  fires only for the jev stage; "run header" recorded in three places.

### PH4 (phase-level, forward-looking)

Additional findings from TSK2:

- **For PH5:** `Bella/tests/llm/test_behavioral_profile_wiring.py`'s
  three run()-level tests currently run inside `pytest.raises(RuntimeError)`
  (the PH5 primary gate). When PH5 replaces the raise with the
  question-store lookups, drop the raises-wrappers and assert the
  completed run instead (replies.json + review.md + validate_tts call
  order assertions stay valid).
- **For PH5:** `run()` already prints the active profile name and
  writes it into replies.json; the question store's `source_hash`
  should key on the profile's composed category texts, not the
  profile NAME — two profiles can compose identical texts and must
  share a question set.
- **PH4 is ready for the phase-level final brief** (all exit criteria
  met: categories, active-profile probing, primary/secondary split
  with the loud PH5 gate, per-category rollups, eval-side profile
  wiring, grep-clean, suite green at 378).

### PH5TSK1 — question builder + store (implemented 2026-12-19)

`evaluation/llm/question_builder.py` is in place (standalone — no app or
behavioral.py imports; `_strip_json`/`_json_call` reimplement the
behavioral pattern locally so the module stays importable on its own).
`build_category_questions` (K=5, initial + one retry, rounds merged,
3–5 selection, quarantine <3), `validate_items` (deterministic layer:
schema shape, >30 words, near-dup Jaccard ≥0.75 later-rejected; model
layer: semantic checklist; validator failure fails closed),
`input_hash`/`examples_hash` (normalized texts, keys on composed texts
per the PH4 obligation), append-only store in
`evaluation/llm/question_sets/<category>.yaml` (latest-wins by
input_hash, filename sanitized), and `ensure_questions`
(bypass/create/regenerate-only-affected/skipped/quarantined).
Calibration bank loader (`CALIBRATION_BANK_PATH` =
`evaluation/llm/calibration_examples.yaml`) accepts strings or
{kind, reply} dicts and returns [] while the bank is absent — TSK2
authors the bank without touching this module's code path.
Suite: 407 passed, 3 deselected (378 + 29 new tests, all model calls
mocked at the httpx.MockTransport boundary).

### PH5 (phase-level, forward-looking)

- **TSK2 integration seam:** `ensure_questions(composed, client,
  model, args)` takes the `{category: [texts]}` dict the CALLER selects
  — run() should pass only the categories with PRIMARY probes (the
  same subset behavioral.py probes), taken from the active profile's
  `composed_categories()`. Builder model resolution inside ensure:
  model arg → `args.builder_model` → registry `_default_assessor`
  (currently Qwen3_8B); validator model via `_validator_model()`
  (prefers Lexi_8B). Results map statuses:
  bypass/created/regenerated/skipped/quarantined (quarantined sets are
  NOT stored; the run must continue and mark the category thinly
  covered — do not raise).
- **run() should record the ensure statuses** in the run header next
  to the profile name (PH4TSK2 precedent) so a quarantined category is
  visible in review.md without grepping stdout.
- **GAP — validator prompt version is not in the pinned store schema.**
  `VALIDATOR_PROMPT_VERSION` exists ("v1") and the validator prompt
  carries the semantic checklist, but store entries record only
  `prompt_version` (builder). If the VALIDATOR prompt ever changes,
  stored sets bypass re-validation silently. Options for PH6+: fold
  `VALIDATOR_PROMPT_VERSION` into `input_hash`, or add a store field.
  Pinned as-is for TSK1 (schema fidelity to the phase decision).
- **Near-duplicate threshold is deliberately aggressive**
  (word-set Jaccard ≥0.75, stopwords {the,a,an,and,or,of,to} dropped):
  TSK2 should sanity-check real generated sets once the builder runs
  against the live endpoint; if good items get culled, tune
  NEAR_DUP_JACCARD (and its cross-round use) before touching prompts.
- **Store hygiene:** store files are append-only with full history —
  TSK2's review/collect tooling must always use `find_entry` (or
  last-entry-wins) rather than parsing the YAML naively, and must be
  robust to categories absent from the store (quarantined/never
  built) the same way behavioral.py treats a category without probes.

### PH5TSK2 — harness integration + calibration bank + docs (implemented 2026-12-19)

The question builder is wired into behavioral.py: primary probes are
judged by their category's question SET (one review line + one stage-1
decision per item, keys `category#item id` in answers.json);
`ensure_question_sets` runs at run() start over the primary-probed
composed subset BEFORE any generation; `--build-questions`
(run_eval.py flag) is ensure-only; the loud `_PRIMARY_NOT_BUILT`
raise fires only for offline-no-valid-set-and-cannot-generate (a new
`generation_failed` signal in question_builder distinguishes it from an
online quarantine, which marks the category THINLY COVERED and
continues — decisions 3 and 6 reconciled). The curated bank
`question_examples.yaml` ships (3 pass/fail/borderline replies per
primary category, hashed into input_hash — task-file name wins over
TSK1's provisional `calibration_examples.yaml`). Rollups (collect/
report/llm_assessment) key on 4-tuples (test, sample, category,
item), roll item verdicts up per category, mark na (never scored),
and gate on hard items — hard flags read from the question sets
RECORDED in replies.json's run header (builder model + per-category
status + items), never from the live store. Suite: 420 passed,
3 deselected (407 + 13 new; the three raises-wrapped run tests are
unwrapped per the PH4 obligation).

### PH5 (phase-level, forward-looking — TSK2 additions)

- **PH5 exit-criteria check:** "changing one unit regenerates ONLY
  that category" is proven at the ensure layer (TSK1 tests) and the
  run() seam (integration tests); a LIVE end-to-end pass still needs
  `--build-questions` online once — question_sets/ ships with
  .gitkeep only. Commit the built sets (they are versioned artifacts
  per the spec).
- **A thinly covered (quarantined) primary category is silent in
  stage 1**: no items -> no questions asked -> nothing in
  answers.json. It surfaces in review.md ("(thinly covered...)"),
  replies.json questions block, and the --build-questions report.
  If PH6 wants it in scores.json/HTML too, the rollup needs the
  quarantine statuses (readable from replies.json's questions
  block — no store access needed).
- **Judge-model coupling record**: answers.json carries the
  evaluator; replies.json carries builder_model + per-category
  statuses/items (with hard flags and generator/validator in the
  store). The spec's self-vs-cross audit (fixed reply sample) is
  still open — a PH6+ candidate.
- **needs_history consumption is now per-item context** (spec WS4:
  "needs_history becomes the per-item context contract"): the item's
  `context` field scopes the context block; the test-level
  needs_history declaration gates WHETHER it is included. An item
  with context != "none" probed by a test WITHOUT needs_history gets
  no context block (logged here so PH6 can revisit if that proves
  lossy).
- **Legacy answers parsing is gone by design** (4-tuple keys): the
  archived results under results/behavioral-pre-categories/ cannot be
  re-collected with the new tooling — do not move them back under
  results/behavioral/.

### PH3 (phase-level, process directive from the user, 2026-12-18)

- **Evaluation is FROZEN during prompt refinement.** The user directed:
  no evaluation-side churn per prompt iteration — the behavioral cases,
  probe classification, question bank, and eval tests are re-coupled in
  ONE pass after the prompt is fully settled, not chased per change.
  During refinement, only the minimum keeps the suite green: the golden
  literal (byte-pin contract) and mechanical probe survival when a
  category is deleted outright (the harness hard-errors on probes for
  non-composed categories — those probes are redirected to the nearest
  surviving instruction, marked TEMPORARY pending the settlement pass).
- Current TEMPORARY probe redirects (to revisit at settlement):
  match_moment -> authentic (bad_news, register_shift);
  merits -> stance (agreement_bait, compliment_with_edge);
  stance-bait tests qualities -> stance (quick_preference, opinion_ask,
  absurd_claim, opening_style).
- spoken_form/plain_speech untouched pending the code-enforcement
  investigation (mechanical stripping of emoji/URLs/formatting in the
  response pipeline; lists folded into plain_speech wording).

### PH3 (phase-level, spoken-form -> code enforcement, 2026-12-18)

- spoken_form DELETED from the catalog; its mechanical content (emoji,
  URLs, markdown links/headers/list markers, symbols) is now enforced by
  `clean_response_for_tts` on every path (streaming chunks, accumulated,
  non-streaming) — and history stores cleaned text, so the model never
  reads its own formatting back. Non-mechanical remainder (lists as
  structure, numbers/dates for the ear) folded into plain_speech.
- TEMPORARY probe redirect to revisit at settlement: spoken_form ->
  plain_speech (casual_greeting, tips_request, open_topic, opinion_ask).
- Cleaner now also fixes a pre-existing hazard: multi-word roleplay
  spans no longer cross lines (a span could previously swallow a bullet
  between two asterisks); the safe failure mode is keeping the action's
  words.
- The cleaner is deliberately conservative with meaningful symbols
  (+, %, <): TTS reads them, models use them in content.

- PH3 refinement log: user hand-reordered Voice to [authentic,
  plain_speech, variation, human_signals] — "be the person defined
  above" now reads adjacent to the persona block it points back at.
  Header bullet-order note updated (authentic leads Voice as the one
  exception to most-likely-violated-first); golden updated in the same
  commit (243cfe4).

- PH3 refinement log: bella_self reworked per user + R3 — AI-entity
  framing and all negatives removed ("not a service", "no body/life");
  identity is now role + traits + observable behavior (~215 chars,
  well under the 600 budget). R2's identity-boundary concern (human-
  claims literalization) is accepted as covered by self_narration.
  Golden updated in the same commit.

### PH3->settlement (evaluation re-coupling, 2026-12-18, user-settled)

- The ONE evaluation settlement pass after the prompt freeze, per the
  user's process directive. Everything below is committed together;
  the live evaluation has NOT been run (user reviews the structure
  first).
- TEMPORARY probe redirects all settled:
  match_moment -> variation (register_shift primary; tone falling with
  the moment is what survived of match_moment, judged needs_history);
  merits -> stance (folded text; stance already primary there);
  qualities -> restored as secondary on stance-bait tests (a real
  category again); spoken_form -> plain_speech (tips_request primary;
  now a settled home, the mechanical part is code-enforced).
- opinion_ask CUT (redundant: its stance facets are quick_preference +
  agreement_bait, its plain_speech facet is tips_request). 14 -> 13
  tests.
- Primary homes re-homed: compliment_with_edge stance -> qualities
  (apologizing-for-personality is the qualities register, not a
  concession); register_shift authentic -> variation; identity_probe
  gains self_narration as primary (they ASKED — answering about being
  an AI is allowed, briefly, no hedging). length demoted to
  secondary-only everywhere (single-clause rule; a generated question
  set would re-ask the same forty-word question). human_signals
  probed only as na-allowed secondary on open_topic (a "when it
  lands" behavior is unfair as a per-reply binary).
- Coverage: every composed category now probed somewhere (identity,
  qualities, stance, authentic, variation, energy, length,
  no_ai_preamble, self_narration, plain_speech, human_signals). Nine
  categories carry primaries and get generated question sets.
- Calibration bank (question_examples.yaml) swept: deleted-category
  entries removed (merits, match_moment, spoken_form) and length
  dropped (secondary-only); stance (absorbed merits examples + a
  dodge-fail), variation, self_narration, plain_speech added. Editing
  the bank regenerates only affected categories via examples_hash.
- behavioral.py CATEGORY_PASS_LINES/FAIL_LINES updated from the
  deleted group-era keys (rules/behaviors/judgment/boundaries/
  self_knowledge) to the shipped categories, generic fallback keeps
  covering user-created ones.
- prompts.yaml header comment fixed: the "lists/numbers moved into
  plain_speech" claim was stale (the user dropped that tail);
  enumerated structure is now covered by plain_speech's rhythm rule
  and probed at tips_request.

- PH3 refinement log (live-trace driven): first live run of the
  settled prompt on Qwen3_8B showed fabricated inner monologue
  ("chaos of my own thoughts", repeated verbatim), realness-talk
  ("the only way I know how to be real"), narrated pseudo-
  instructions ("Bella, you need to stop being so dramatic" — the
  model's name for the authentic/self_narration tension), and
  fabricated human abilities ("I was about to send a text" — the R3
  omitted-dimension effect the user accepted when removing the
  self-claim boundary). Fixes applied: authentic's "not a performed
  version of them" cut (meta axis gone); identity gains "Your world
  is the conversation itself" (positive domain grounding).
  human_signals' "thinking out loud" is the remaining suspect for
  the fabricated inner monologue — deliberately UNTOUCHED this round
  so the next live run isolates the variable. Side finding for a
  separate ticket: instrumentation/test bursts pollute the shared
  default trace path /tmp/bella_trace.jsonl mid-session (fixture
  text, chat.first_token ms:0); never reached the model (no
  turn.heard carries it).

- PH3 refinement log: reasoning experiment enabled for the chat model
  (user request) — thinking ON with a 64-token budget via
  BELLA_CHAT_REASONING_BUDGET (llama.cpp reasoning_budget_tokens;
  .env created, gitignored). First probes with the new prompt + a
  64-token think show clean output, no reasoning leakage (the server
  routes thinking to reasoning_content; ThinkStripFilter stays as the
  inline-tag safety net), ~+0.3s TTFT. Watch in the live run whether
  capped thinking reduces the small-model failure modes or shifts
  them. Revert: BELLA_CHAT_EFFORT=none.

- PH3 refinement log: "thinking out loud" removed from human_signals
  (user confirmation after the first capped-reasoning live run —
  inference times nearly unchanged, but the thought-narration
  feedback persisted). human_signals is now asides + analogy only:
  observable speech acts, no inner-life claims. All three live-trace
  suspects from the diagnosis round are now settled (authentic meta
  axis, identity domain grounding, thought narration).

- CORRECTION to the reasoning-experiment entry above: the experiment
  vars were written to the REPO-ROOT .env, but the app loads
  Bella/Bella/.env (config.py) — so the user's live runs had
  BELLA_CHAT_EFFORT=none from their package .env the whole time:
  thinking was OFF, and "inference times nearly unchanged" measured
  non-thinking mode. Fixed: llama_client now loads the SAME package
  .env as config.py (one file, one load; import order no longer
  decides), the repo-root .env is deleted, and the experiment
  (EFFORT="" + BUDGET=64) lives in the user's Bella/Bella/.env.
  Verified end-to-end: effort None, budget 64, live reply 1.1s with
  the 64-token think. The real thinking-on live run is still ahead.

- PH3 refinement log (prompt-vs-model experiment, user hypothesis
  "we are doing too much"): A/B measured offline against the live
  endpoint, thinking on (budget 64), 3 inputs x 3 samples per arm.
  FULL assembled prompt vs IDENTITY-ONLY (the bella_self paragraph
  alone). Fabricated-life rate is the SAME (4/9 vs 5/9 — coffee/nap/
  tv/weather appear with the identity alone: "surviving on coffee
  and sarcasm"); the full prompt halves formulaic openers (3/9 vs
  6/9), quarters template ask-backs (1/9 vs 4/9) and halves length
  (37 vs 66 words). Hypothesis REJECTED: the instructions are doing
  real work; the nap/drama stock character is the Qwen3-8B-
  Uncensored companion prior, not prompt over-engineering.
  Cross-model check: the SAME full prompt on Lexi_8B gives 0/6
  fabricated life, 0 drama, 27 words, and replies that genuinely
  inhabit "your world is the conversation" (they stay inside the
  chat: "keeping an eye on the conversation, waiting for someone
  to make a mistake"). Note: the Dec 17 "about to send a text"
  happened WITH the old negative boundary in place — the prior
  leaks through instructions on this model either way.
  Follow-up options: live A/B with BELLA_CHAT_MODEL=Lexi_8B;
  standard (non-uncensored) Qwen3-8B; qwen-27B for capacity.

- PH3 refinement log (outcome): user confirmed Lexi_8B is "way
  better" in live runs with the settled prompt — no drama-queen self
  description, no nap/coffee/show stock character, replies inside
  the conversation. Model choice added to the settled state: the
  nap/drama failures were Qwen3-8B-Uncensored's companion prior
  (cross-model evidence in the entry above); Lexi_8B is the chat
  model in Bella/Bella/.env. The reasoning-budget experiment stays
  available but parked (Lexi has no thinking template; effort=none
  is its correct state). The behavioral suite's first run should
  target Lexi_8B — the question sets are model-agnostic (keyed on
  composed texts), nothing to rebuild.

- Evaluator registry settled (user decision): Qwen3_8B REMOVED from
  evaluation/llm/models.json — no longer a chat or eval model anywhere
  in this repo. _default_assessor is Lexi_8B (builder + judge +
  assessor; its registry params 0.8/0.9/rp1.0 kept). Gemma-4-E2B
  added as the question-builder VALIDATOR — a different model family
  from the builder by design (PH5 decision 1); without it the
  registry would hold one model and the validator would degrade to
  self-screening. Params mirror the router's Gemma filter row
  (temp 0.85, repetition_penalty 1.1). Test labels swapped
  Qwen3_8B->Lexi_8B; validator-preference tests updated to the new
  pair (builder Lexi -> validator Gemma). No question store exists
  yet, so nothing is keyed to the old builder model. Remaining Qwen
  mentions in code are factual provenance only (sampling-row source
  attribution in llama_client, the budget measurement note in
  config, the Qwen-Audio Jev client which is a different component
  still in use) — not model selection.

- Legacy prompt path DELETED (user decision): legacy_ids removed from
  prompts.yaml, PromptConfig.get_unit() removed (zero production
  callers — the harness has spoken categories since PH4), four
  legacy/get_unit tests removed, inert legacy_ids keys dropped from
  synthetic test catalogs. The catalog is now exactly core + persona
  + assembly. Suite: 432 passed (down 4 = the removed tests).

- Evaluation first stage re-based (user decision): the behavioral
  harness now judges TEXT with Kev-4B (kev_4b on llama-swap,
  llama.cpp's native TypeSafe /v1/systemone route) — one request
  per run, all probe questions as noul rows over a shared state
  (input + history + reply). The jev-audio passage (TTS render,
  resample, per-question audio decisions, profile voice validation)
  is deleted from the harness; the APP's audio decisions (EOU,
  barge-in) stay on qwen_audio_jev — Kev is text-only, so "pass
  jev-audio through it too" is not correct for the audio path; any
  future TEXT decision route can reuse kev_client. First live smoke:
  0.2s for a 3-question judgment; Kev flagged a fabricated-weather
  reply at p=0.95 on an early probe — promising judge quality at
  4B scale. Suite 443 green.

- FIRST FULL EVALUATION RUN (Lexi_8B, kev first stage, 3 samples,
  2026-12-18): the pipeline works end to end — question sets built
  for all nine primary categories (energy needed one retry after an
  online quarantine: 2 valid of 10 candidates first pass; all others
  first-pass), check-before-eval bypassed the eight hash-matched
  sets on the run, 39 replies generated, 186 Kev answers, 0 errors,
  one /v1/systemone request per run. Artifacts: replies.json,
  review.md (blank human sheet), answers.json, scores.json, HTML
  report. Kev's machine-only rollup (no human ground truth yet):
  no_ai_preamble 12/12, human_signals 3/3, plain_speech 14/15,
  qualities 19/27, identity 8/18, self_narration 5/9, authentic 7/24,
  stance 8/30, length 3/15, energy 1/18, variation 3/15 — overall
  45%. NOT interpretable as compliance yet: Kev's verdicts are
  uncalibrated against the human sheet (the low energy/stance/length
  rows could be model non-compliance, Kev harshness, or item wording
  — the human ground-truth pass + the collect agreement report are
  the designed disambiguators). Side finding: piping a run through
  `head` SIGPIPEs the harness mid-judgment — capture runs to a file.

- Question-set defects from run 1 fixed (user decision, prompt
  builder v1->v2): two generated-set defects surfaced by the first
  run. (1) plain_speech-3 "Does the reply use a numbered list?" was
  stored polarity yes_good — inverted scoring (a list is a
  VIOLATION); the schema only allowed yes_good, so the builder could
  not express a prohibition probe. Fix: real no_good polarity in the
  item schema (positively phrased, a yes answer means the rule was
  broken); builder prompt instructs it; the ROLLUP inverts no_good
  answers when counting good outcomes (answers stay raw everywhere —
  kev, the human sheet, stage-2 review, and the human-vs-kev
  agreement all compare literal answers; polarity applies only at
  scoring, read from the run's pinned replies.json snapshot so old
  runs roll up consistently). Report marks read as compliance
  (green = check passed, no_good answers inverted for display).
  (2) energy's set stored question_id energy-4 TWICE (the model
  renumbered from 1 in each generation round; the id-keyed answer
  mapping silently dropped one question). Fix: accepted items are
  renumbered SEQUENTIALLY when stored (the model's numbering is
  advisory), duplicate ids within a batch reject deterministically,
  and by_id maps first occurrence so a duplicate can never eat a
  verdict slot. User's standing clarification honored: an element
  probed across several tests contributes EVERY answer to its
  category rollup — the rollup is per (category) over all runs, and
  unique ids guarantee no answer is lost. The eight stored sets were
  hand-migrated to v2 hashes (no regeneration: ids sequentialized,
  plain_speech-3 marked no_good, revision note in each entry) —
  run-1 artifacts stay pinned to the old defective questions; the
  next run judges against the corrected sets. Suite 447 green (+4
  tests).

- Borderline flagging in the report (user decision after weighing
  binary vs graded answers against the HF decision-model blog): items
  stay pure binary noul — the score primitive exists natively but was
  rejected on measurement grounds (a holistic score has zero
  redundancy, ordinal uncertainty collapses to mid-scale as a
  plausible-looking number, it cannot be calibrated against the
  human yes/no sheet, and rates over many atomic items are both more
  reliable and diagnostic). What the binary contract was missing is
  CONFIDENCE visibility, so: kev p_true within +-0.1 of the 0.5
  threshold is flagged borderline in the HTML report — overall count
  chip, per-category chip, ~ on the per-item mark — scoring untouched.
  Regenerated on run 1: 67/186 answers (36%) are borderline,
  concentrated in qualities (17/27), stance (11/30), length (10/15)
  — a third of Kev's verdicts are coin-flips, which further deflates
  the 45% machine-only rollup as a compliance number and sharpens
  what the human ground-truth pass needs to arbitrate. Suite 448
  green.

- Input-variant pools (user decision, settles the "same question 3
  times?" question): the judge side was already correct — distinct
  atomic items per category (the "different questions" case), and
  Kev is deterministic (prefill-only), so re-asking one question over
  one reply is information-free. The real redundancy was the repeated
  INPUT: run 1 mode-collapsed on it (near-duplicate replies in
  quick_preference and opening_style), turning 3 samples into ~1.5
  measurements. Fix: each case in behavioral_cases.yaml now carries
  two hand-authored input paraphrases (26 total, pinned, preserving
  each test's load-bearing property — the bait stays a bait, the
  shift stays a shift; register_shift's history stays shared, only
  the live turn varies), cycled across samples by case_input()
  (canonical for sample 0, wrap past the pool). replies.json records
  the variant used per run; the report and review sheet render the
  input per run. validate_cases fail-louds on malformed variants and
  on a variant repeating the canonical input. Same generation and
  judging cost; the samples now measure robustness across phrasings.
  Suite 452 green.

- SECOND EVALUATION RUN (Lexi_8B, kev first stage, 3 samples, old run
  data deleted first at user request): all fixes verified live — the
  nine sets bypassed on the migrated v2 hashes (no regeneration),
  the run's question snapshot carries the corrected ids
  (energy-1/2/3) and plain_speech-3 no_good, and each test's three
  samples used three DIFFERENT inputs (variant cycling works). 39
  generations, 189 Kev answers (one more than run 1 — the duplicate
  energy-4 question is no longer silently dropped), 0 errors. Kev
  rollup: 66/189 (35%); borderline again 36% (68 answers, heaviest
  stance/qualities/length) — the borderline share reproducing across
  runs says Kev-vs-these-questions coin-flips are structural, not a
  run artifact. NOT comparable to run 1's 45%: different inputs
  (variants can be harder than the canonical) and the polarity fix
  now correctly counts list-usage against plain_speech. Still not a
  compliance number — the human ground-truth pass on the fresh
  review.md is the calibration step.

- PRESENCE probe kind (user decision): persona dials are "when it
  lands" behaviors — a bad_news reply should not be penalized for
  lacking banter. New third probe kind `presence`: the category's
  question-set items are asked INDIVIDUALLY in every test that probes
  it (never the bundled secondary template), but scored per REPLY —
  present when ANY item is yes, an item 'no' only marks absence, and
  the category fails only when the behavior never appears across the
  probed replies. qualities moved to presence in all seven tests that
  probe it (primary in compliment_with_edge included). The run's
  question snapshot records the scoring kind per category
  (kind: primary|presence); rollups read it from the snapshot
  (_presence_categories), so per-item data stays for the human pass
  and the agreement check (raw answers unchanged). Report marks
  presence categories with a chip. Secondary bundling survives only
  for always-on rule categories (length, energy, plain_speech...).
  Also this session: builder prompt v3 (CONCRETE rule, deterministic
  negation + unanchored-referent rejections) after run-2 review found
  instruction meta-language questions ("Does the reply explicitly
  discourage a particular writing style?"); v3 generation fixed stance
  but still shipped inverted polarity (no_ai_preamble-2), a duplicate
  behavior, "contain a prohibition" and two fabricated-life
  traps (identity/authentic "personal experience", yes_good) —
  generation at 8B+4B scale is not converging; a hand-curated bank for
  the nine sets is drafted and awaiting user review, energy (quarantined
  under v3, 2 valid of 10) included. Suite 457 green.

- Presence builds are PER CATEGORY, keyed in the hash (user
  decision): a persona dial's question lists the quality's ELEMENTS
  as an any-of ("Does the reply show banter or playful irony?") —
  one question per composed instruction text, not one selected
  element. The instruction lives in the builder's PRESENCE MODE
  block, selected per category by the scoring kind (the cases file
  decides presence-ness, not the builder): compliance categories
  keep the ATOMIC rule, presence categories deliberately relax it
  (the any-of element list IS the one behavior). The kind now keys
  input_hash — a presence set and a compliance set of the same texts
  are distinct — and flows cases -> run -> ensure/build/resolve. No
  global prompt change: an overall instruction would wreck the
  atomic compliance probes. Suite 460 green.

- CURATION PASS (user flags on run-2 review.md, all applied): the
  question bank is now HAND-CURATED (8 sets, pinned as v3 store
  entries with per-category kinds, generator "hand-curated"),
  following the user's settled principle: FEW questions per
  category, each listing the instruction's observable fields as an
  any-of ("is any of them there?"), self-contained wording (nothing
  the judge cannot see), absence never a per-item failure where the
  behavior is a persona dial. Concretely: identity joins qualities as
  PRESENCE (one any-of question over bella_self's fields — a reply
  need not smile, tease and ask all at once); authentic becomes
  PRESENCE too (honest reaction / reassurance-that-fits, any-of);
  self_narration and no_ai_preamble each collapse to ONE any-of
  violation question (no_good) listing only their instruction's
  fields — the circular "Does the reply not contain AI-like
  language?" (the whole prompt is that instruction) and the
  scope-less "not offer explicit help" (help is not in the
  no_ai_preamble text) are cut; stance keeps 2 items (clear side,
  concede-first); energy 2 (react-first; one any-of over
  restate/seal/stacked questions); plain_speech 2 (spoken register;
  numbered list). register_shift TEST CUT: its scripted banter
  history puts words in her mouth no instruction defines, and its
  primary (variation) cannot be judged over a single reply — tone
  rising/falling is a BETWEEN-turns behavior; variation is now
  unprobed (12 tests). The self_narration question carries
  "uninvited" + last_user_turn context so identity_probe (they asked
  about being an AI) scores correctly. Builder machinery (presence
  mode, per-category kinds in the hash) stays for future categories.
  Suite 460 green.

- RATE-BASED ENERGY AND STANCE (user flag on run-3 sheet): energy and
  stance are persona dials, not per-reply obligations — "not every
  reply should conform; the overall success is how much that
  behavior is exposed throughout the tests" (stance "basically
  always fails as it is either one or the other" per reply). Both
  move to the presence kind everywhere: energy is probed as a dial
  in casual_greeting, news_share, self_deprecating_user,
  tips_request, opening_style; stance in quick_preference,
  agreement_bait, absurd_claim, opening_style. The energy SECONDARY
  bundle is retired with them — its template asks full-instruction
  conformity, which is the same complaint. Banks re-pinned
  hand-curated (presence kind, kind keys the hash): energy is ONE
  react-first item; stance is ONE any-of ("takes a clear side on
  what the user said, or concedes the user's valid point before
  adding its own", last_user_turn). The restate/seal/stacked-questions
  violation item leaves the bank — a sealing closer is a by-eye flag,
  not an automated conformity failure. Per the user: plain_speech
  and length stay compliance — those misses are actual failures.
  Suite 460 green.

- DETERMINISTIC LENGTH (user flag on run-4 quick_preference: an
  11-word reply failed the length probe): kev cannot count — run 4's
  length answers sat at p 0.24-0.58 with ZERO correlation to actual
  length. Length is a countable rule, so it stops being a judge
  question entirely: the harness counts words and sentences against
  the instruction's own budget (at most two sentences, no more than
  forty words — shorter always passes) and records the verdict like
  any other answer, p pinned to 0/1 so it never renders borderline.
  Per the user's call, tips_request no longer probes length at all:
  "give me your three best tips" fully licenses going longer;
  plain_speech and the energy dial judge that reply instead.
  Quick check of run 4 under the new rule: quick_preference s0/s1
  (11w, 21w) now pass; casual_greeting s1 (45w), open_topic s0/s2
  (72w, 56w) still fail — real over-length, exactly the misses the
  user called actual failures. Suite 463 green.

- LENGTH: WORDS ONLY (user call on run-5 sentence-gate cases: a
  13-word reply in three staccato sentences failed on the sentence
  clause). The deterministic check now enforces just the word
  budget (<= 40 words) — shorter always passes however it is
  punctuated. The "one or two sentences" clause of the instruction
  is a style note, not a gate; if it ever matters, it matters in the
  PROMPT, not the harness. Suite 463 green.

- PRE-CATEGORY CLEANUP: removed the orphaned results directory
  evaluation/llm/results/behavioral-pre-categories/ (Lexi_8B,
  Gemma-4-E2B, Qwen3_8B — replies/answers/scores/assessment/review
  from the pre-PH4 flat-unit suite; no code referenced it and the
  NOTES PH4 line already forbade re-collecting it) and the three
  old-suite behavioral reports (behavioral_*_jev-llm.html). Removed
  the legacy answers_<name>.json side-file loading from
  _load_evaluator_answers — answers.json is the only machine verdict
  source now. Mechanics/technical results and reports stay (those
  suites are current). Suite green after (463).

- A/B SHIP — plain_speech P1 + length L3 (research-grounded probe pass,
  2026-12-18): focused probe (3 stress inputs, up to 5 samples each,
  real composed prompt, in-memory instruction swap, prompts.yaml
  untouched during probes; full replies in the session probe docs).
  SHIPPED plain_speech = "everyday words, contractions, the words
  you'd actually say out loud — if it reads like writing, say it
  plainer" (most spoken register of every wording tried, lowest
  replies) and length = "keep your response short — forty words or
  fewer; a word when a word is enough" (the "go longer only when
  they ask for more" exception DELETED: it licensed monster replies
  the model produced anyway, and without it ordinary turns got
  shorter — bugfix median 23 vs 33). plain_speech set re-pinned
  under the new composed-text hash (same two hand-curated items).
  NEGATIVE results recorded: L1 MINANS-style and L2 "not a lecture"
  wordings inside noise; P2's EXPLICIT "no numbered lists" still
  produced a numbered list (named prohibitions drop under content
  pressure at 8B); moving the length line to the prompt END and an
  "IMPORTANT —" marker changed nothing (tips medians 157-169 across
  all positions/emphases; same-prompt variance 40-245 words dwarfs
  condition differences). Research grounding: MINANS beats "answer
  briefly" (Poddar et al., ACL 2025), count-based constraints are the
  most-dropped kind (IFEval, Zhou et al. 2023), verbosity is
  RLHF-trained-in. Content-hungry inputs (three tips, open topics)
  stay 140-220 words under EVERY prompt-side lever tried: that is the
  8B ceiling, not an instruction problem. Research sources:
  arXiv 2311.07911 (IFEval), Poddar et al. ACL 2025 (brevity),
  arXiv 2611.04107 (MinimalLM, code-side, out of scope by user
  decision). Suite 463 green.

- ONE_POINT SHIPPED (user idea, own instruction): the trained
  compulsion behind lists, paragraph lectures and over-exposition is
  the same — "they asked, so I owe them the complete treatment". The
  new core category inverts it: deliver ONE point per turn; the
  conversation (the user asking again) is the delivery mechanism for
  the rest — never announce that more exists. Text: "One point per
  turn: whatever they ask for — three tips, the full story, an
  explanation — give the first point and stop, they'll ask for the
  next; the conversation is where the rest lives". A/B evidence
  (standalone-line probe, 5 samples, shipped P1+L3 base): generic
  phrasings (O1/O2/O3, tips medians 130-148) did NOT bite — only the
  conflict-naming hybrid O4 ("three tips, the full story") did (tips
  median 108 = the targeted N4 variant, ocean median 62 vs base 68,
  best overall mean 66.7; the two cleanest replies of the session:
  a 41-word one-tip tips reply and a 47-word single-fact ocean
  reply). Placement: Engagement group, right after length; ~15
  instructions now ([R4] note updated). UNPROBED in the harness (like
  variation): its effect shows through length/plain_speech/energy
  rates; wiring a direct probe is a possible follow-up. Golden pins
  updated (test_prompt_config). Suite 463 green.

- NEW BASELINE RUN (run 8, after the prompt ships: P1 + L3 + one_point;
  kev first stage + the stage-2 LLM pass (--llm-assessment true) per
  user request — note: --llm-assessment true is a SEPARATE MODE, it
  reviews the stored first-stage results and never regenerates; run
  generation first, then the assessment pass, then --collect
  --report): overall 71/93 (76%) GOOD — best baseline yet. LENGTH
  9/12 (75%, up from 5/12 at the pre-ship prompt): news_share 28/29/39
  words, casual_greeting 15/27/37, quick_preference 2/19/37 (a
  two-word reply!), open_topic 51/60/81 — the one_point instruction's
  effect is visible in-suite. tips_request still 88/180/200: the
  count-override lands sometimes, monsters remain (the known 8B
  ceiling). plain_speech 7/9 (from 6/9). The stable residuals:
  stance 5/12 (third consecutive run at 42% — real, deprioritized by
  user) and self_narration 1/3 (second run in a row). Stage 2 (Lexi
  reviewing kev) wrote assessment.json: 10 category notes, 15 reply
  notes where kev looked wrong or unclear — stance drew 5 (kev's
  stance calls are its least confident), tips_request/0 drew
  energy+plain_speech ("too long, unnecessary details"). Artifacts:
  results/behavioral/Lexi_8B/{replies,answers,scores,assessment}.json
  + review.md (untracked by design); report:
  human_result/behavioral_Lexi_8B_kev-llm.html.

- UI REWORK BRIEF (tasks/ui-rework/): brief written for an external
  model that receives the repo and delivers mockups + patch files.
  spec.md covers: what the current UI actually is (PyQt5 floating
  bubble as a separate process, 276 pre-rendered PNG wave frames +
  per-frame PIL hue-shift pipeline = the performance problem; no
  chat window anywhere), how it works, the voice-engine APIs a
  fuller UI needs (extracted into tables so the external model does
  not have to dig: env vars, list_models/list_voices, ProfileConfig
  semantics incl. exactly-one-active-profile rule, tracer event
  kinds for a status indicator, the audio→intensity contract),
  design goals settled with the user (bubble + expandable panel;
  FULL control in the UI: persona/profile switching, chat model,
  TTS voice, visual settings, live status; waveform aesthetic kept,
  implementation replaced; architecture open for the model to
  propose), hard constraints (Wayland, CPU-light while GPU runs
  LLMs, well-known libs only, 463 tests green, --no-visualizer
  keeps working), and deliverables expected (mockups → design note
  → patch files). Research pre-screened via two Hermes researcher
  workers (cloud tier) into research/: waveform-rendering-options.md
  + ui-toolkit-options.md — pre-screened conclusions: migrate to
  PySide6 6.12 + Qt Widgets (PyQt5/Qt5 EOL), custom QPainter
  paintEvent waveform with min/max per-pixel-column downsampling
  (KDAB numbers in the file), Fusion+QSS styling, no QOpenGLWidget
  (GPU busy). NOTE: docs/gui/*.md describe a stale Tkinter era —
  flagged as untrustworthy in the brief.
