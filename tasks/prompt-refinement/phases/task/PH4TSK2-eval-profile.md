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

- [ ] NOTES.md read; PH4TSK1 final brief read.
- [ ] validate_tts at eval start; profile voice in TTS rendering.
- [ ] README updated; tests added; `make test` green.
- [ ] Final brief appended; discoveries to NOTES.md.
