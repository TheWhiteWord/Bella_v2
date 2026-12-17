# PH2TSK2 — TTS voice plumbing

## Project intro (short)

The profile model from PH2TSK1 carries `tts: {model, voice}` fields. This
task wires them into the app and validates them against the endpoint, per
the phase file's decision 6 and spec WS1 ([R3] §6: voice is a validated,
independently changeable profile field — never bundled with a persona).

One task at a time: this task only, and only after PH2TSK1 is green and
verified. Read `tasks/prompt-refinement/phases/NOTES.md` first.

## Files to work with

- `Bella/src/llm/profile_manager.py` — add `async validate_tts()`:
  when the active profile sets a voice (and/or model), fetch the
  endpoint's voice list via `src/inference/config.py::list_voices`
  (target model = profile model if set, else `config.tts_model()`);
  if the configured voice is absent, raise an error listing the
  available voices (message shape mirrors `RemoteTTS`'s existing
  voice error). No-op when the profile leaves both null.

- `Bella/main.py` — `init_tts_engine`: read the active profile (the
  `ProfileConfig` instance the app already owns after TSK1 wiring —
  if the app does not yet construct one, construct it once at startup
  and pass it down) and pass `model=`/`voice=` to `RemoteTTS(...)`
  ONLY when set (None keeps the `.env` default). Call
  `await profile.validate_tts()` during `validate_endpoints` (eager,
  after the existing endpoint checks), so a bad voice fails startup
  with the available list.

- `Bella/tests/` — tests with mocked `list_voices` (follow the existing
  mock patterns under `Bella/tests/inference/`): profile voice set +
  present in list -> ok; absent from list -> error listing voices;
  both null -> no call made; profile model override changes the model
  queried. App-level: `init_tts_engine` passes profile values when set
  (mock `RemoteTTS`).

## Constraints

- Do NOT touch prompts.yaml, the catalog, or the golden.
- No changes to `RemoteTTS` internals (its constructor already accepts
  model/voice with env fallback).
- No new dependencies.
- Do NOT commit.

## Checklist

- [x] NOTES.md read; PH2TSK1 final brief read.
- [x] `validate_tts()` implemented + wired into startup.
- [x] `init_tts_engine` honors profile model/voice.
- [x] Mock tests added; `make test` green.
- [x] Final brief appended to THIS file; discoveries to NOTES.md.

## Final brief — PH2TSK2 (implemented 2026-12-18)

**What was done.**

- `Bella/src/llm/profile_manager.py`: async `validate_tts()` on
  `ProfileConfig`. No-op when the profile's voice is null (a model
  override alone has nothing checkable against the voices route — no
  call is made). When the voice is set, it fetches the endpoint's list
  via `src/inference/config.py::list_voices` with the target model =
  profile `tts.model` when set, else `config.tts_model()`, and raises
  `ProfileConfigError` with RemoteTTS's exact message shape
  ("Voice '...' is not available for model '...'. Available voices:
  [...]") when the voice is absent. An endpoint without the voices
  route (empty list) is TOLERATED — mirroring `RemoteTTS.check()`'s
  nicety semantics, which deliberately passes when the route is
  missing (a strict "absent from list" reading would break such
  endpoints). Module docstring updated.
- `Bella/main.py`:
  - `init_tts_engine(sink_name=None, profile=None)` passes
    `model=`/`voice=` to `RemoteTTS(...)` ONLY when the profile sets
    them (None keeps `.env` — verified: with the shipped `bella.yaml`
    nulls, RemoteTTS is constructed with no model/voice kwargs, i.e.
    env fallback, exactly as before). Prints the active overrides.
  - `main_interaction_loop` constructs `ProfileConfig()` ONCE, eagerly,
    at startup and passes it to `init_tts_engine` and
    `validate_endpoints` — a broken active profile now fails startup
    here, not on the first utterance (aligns with the PH2 phase-level
    NOTES entry).
  - `validate_endpoints(model, tts_engine, profile=None)` calls
    `await profile.validate_tts()` eagerly AFTER the existing chat/STT/
  TTS endpoint checks (constructing the profile if omitted); prints
    "Profile TTS overrides OK" when overrides are active.
  - Both functions keep `profile` optional (default: load the active
    one) so existing callers/tests stay source-compatible.
- `Bella/tests/inference/test_profile_tts.py` (new, 10 tests, offline,
  `list_voices`/`list_models`/`RemoteTTS` mocked): voice present -> ok
  (queried with the .env model); voice absent -> error listing voices
  (message shape asserted); both null -> no call made; model override
  changes the queried model; model-only -> no call; empty list
  tolerated; `init_tts_engine` passes profile values (kwargs asserted)
  and keeps `.env` when null / when the profile is omitted;
  `validate_endpoints` calls `validate_tts` exactly once, eagerly.

**Files touched.** The three above; `RemoteTTS`, `prompts.yaml`, the
catalog, and the golden untouched per constraints.

**Test evidence.** `make test` from repo root: **360 passed, 3 deselected,
1 warning in 21.60s** (350 baseline + 10 new). All pre-existing
main.py-importing tests (barge-in loop, streaming turn, transcript
fidelity, turn-taking wiring) still green.

**Deviations / interpretation calls** (all pinned by tests):
1. **No-op condition is "voice is null", not "both fields null"** — a
   model-only override makes no voices call (nothing to validate
   against that route; the model itself is validated by
   `RemoteTTS.check()` in validate_endpoints, since the engine carries
   the override).
2. **Empty voice list tolerated** (RemoteTTS.check() semantics), rather
   than erroring on "absent from list" — see above.
3. `ProfileConfigError` (not `ValueError`) carries the RemoteTTS-shaped
   message: precise type for callers, same message for humans.
4. Extra observability prints (active/OK overrides) — small, useful at
   startup; noted in case the orchestrator wants them gone.
