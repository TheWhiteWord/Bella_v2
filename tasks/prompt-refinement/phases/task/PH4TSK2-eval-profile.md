# PH4TSK2 — evaluation-side profile wiring + docs

## Project intro (short)

After PH4TSK1 the harness is category/profile-aware for probing. This task
finishes the profile wiring on the EVALUATION side (obligations filed in
NOTES.md by PH2TSK2) and updates the docs.

One task at a time: only after PH4TSK1 is green and verified. Read
NOTES.md first.

## Files to work with

- `evaluation/llm/behavioral.py` — evaluation start runs
  `await profile.validate_tts()` when a behavioral run will TTS-render
  (the Jev stage); `_tts_render` honors the active profile's
  `tts.model`/`tts.voice` when set (None keeps the env default) so Jev
  judges the voice the user actually hears. The run header/`replies.json`
  records the active profile name.
- `evaluation/README.md` — update the behavioral-suite section to the
  category/profile model (categories from the active profile;
  primary/secondary probes; primary raises until PH5; per-category
  rollups). Keep the extension contracts accurate.
- `Bella/tests/llm/` — offline tests: profile voice honored in the render
  payload (mock), validate_tts called at run start when the jev stage is
  selected, profile name recorded.

## Constraints

- No app-code changes; no changes to cases or probe logic (TSK1's).
- Offline tests only.
- Do NOT commit.

## Checklist

- [x] NOTES.md read; PH4TSK1 final brief read.
- [x] validate_tts at eval start; profile voice in TTS rendering.
- [x] README updated; tests added; `make test` green.
- [x] Final brief appended; discoveries to NOTES.md.

## Final brief — PH4TSK2 (implemented 2026-12-18)

**What was done.**

- `evaluation/llm/behavioral.py` (evaluation-side profile wiring, the
  PH2TSK2/PH4 phase-level obligation):
  - `run()` grabs the active `ProfileConfig` from the composer
    (`prompt_config.profile`) and, when the Jev stage is selected
    (`--first-stage jev` — the only stage that TTS-renders), awaits
    `profile.validate_tts()` BEFORE any generation, so a bad profile
    voice fails the run with the available list instead of surfacing
    mid-judgment. Prints the active profile name at run start.
  - `_tts_render(client, text, profile)` honors the profile's
    `tts.model` / `tts.voice` when set (None keeps the `.env`
    default) — Jev now judges the voice the user actually hears;
    `_jev_evaluate` passes the profile through. The Jev section
    comment states the profile-voice guarantee.
  - The active profile name is recorded in the run header /
    `replies.json` (top-level `"profile"` key) AND in the review
    sheet header ("Category texts come from active profile '<name>'
    ..."), so the human evaluator knows which persona produced the
    replies.
- `evaluation/README.md` — behavioral section rewritten to the
  category/profile model: probes reference category ids resolved
  against the active profile's composed categories; the primary/
  secondary/needs_history declarations (primary = variable, fails
  loudly until PH5; secondary = the fixed template with '; '-joined
  effective texts); probe-only-if-composed; profile name in
  replies.json; per-category rollups (per-unit scoring gone by
  design); Jev renders with the active profile's TTS model/voice
  (validated at run start); stage-2 notes are per category. The
  `--first-stage` / `--llm-assessment` flag rows updated to match.
  Two stale inaccuracies fixed while there: the README claimed stage
  2 writes `assessment_<stage1>.json` (the code writes
  `assessment.json`) and that stage-1 llm makes "one JSON call per
  reply covering all its probed units" (it is one call per reply x
  probed CATEGORY). The extension contracts (Add a model / Add a
  model type) needed no changes — they never mentioned units.
- `Bella/tests/llm/test_behavioral_profile_wiring.py` (new, 6 tests,
  fully mocked/offline): render payload honors full profile overrides
  (exact payload asserted); profile nulls keep `.env`; a partial
  override keeps the other `.env` default; `validate_tts` is awaited
  at run start with the Jev stage — pinned to happen BEFORE any
  generation (the recorder notes the generation count at validation
  time, asserted 0); no validation without the Jev stage;
  `replies.json` records `profile: "bella"`, the model id, and one
  mocked run per test. The full-run tests run inside
  `pytest.raises(RuntimeError)` — a full run still raises on primary
  probes at review build (the PH5 gate, by design); the tests assert
  the wiring happens before that raise and that `replies.json` is
  already written.

**Files touched.** The three above; no app code, no cases/probe
logic, `mechanics.*` untouched per constraints.

**Test evidence.** `make test` from repo root: **378 passed, 3 deselected,
1 warning in 21.74s** (372 baseline + 6 new).

**Deviations / interpretation calls.**
1. **The validate_tts condition is `first_stage == "jev"`** — the only
   flow that TTS-renders. Stage-2 (`--llm-assessment`) reviews stored
   text and needs no voice; the `none` stage renders nothing.
2. **"Run header" recorded in three places**: `replies.json`'s
   top-level `"profile"` key (the authoritative record), a console
   print at run start, and the review-sheet header line (the human
   evaluator sees which persona produced the replies). Cheap, all in
   the spirit of the directive.
3. The full-run tests necessarily end in the PH5 raise — documented
   in the test docstrings; when PH5 replaces the raise with the
   question store, those tests' `pytest.raises` wrappers should be
   dropped (filed in NOTES for PH5).
