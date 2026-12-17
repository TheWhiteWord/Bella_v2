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

- [ ] NOTES.md read; PH2TSK1 final brief read.
- [ ] `validate_tts()` implemented + wired into startup.
- [ ] `init_tts_engine` honors profile model/voice.
- [ ] Mock tests added; `make test` green.
- [ ] Final brief appended to THIS file; discoveries to NOTES.md.
