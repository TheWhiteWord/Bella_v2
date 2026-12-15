# PH1TSK3 — Config accessors + live wire smoke

Project: Bella, a realtime voice assistant against a local inference
plane. Feature: turn-taking (Jev EOU + barge-in); this task finishes
PH1: the flags and the proof the client works against the real plane.
Plan: `tasks/turn-taking/plan.md` (PH1); phase file:
`tasks/turn-taking/phases/PH1-jev-decision-client.md`.

One task at a time. Before starting, read `phases/NOTES.md` — entries
against this task plus phase-level entries. After finishing, append a
final brief here and file discoveries to NOTES.md.

## What to build

Files:

- `Bella/src/inference/config.py` — add the two accessors beside
  `stream_chat()`; extend the module env-var docstring.
- `Bella/tests/inference/test_config.py` — existing accessor tests
  (the `stream_chat` tests are the template).
- New: one live test (`-m live`) that exercises the client against the
  actual plane, in `Bella/tests/inference/test_jev_client.py` or a
  sibling.

## Directives

1. `eou()` and `barge_in()` accessors: dotenv/env read, truthy
   convention identical to `stream_chat()` (unset or empty = default;
   falsy set = "0", "false", "off", "no", case-insensitive). Default
   OFF for both (unset = off — note this DIFFERS from stream_chat,
   where unset = on; the docstrings must state the default plainly).
2. Document both in the module's env-var docstring list.
3. Accessor tests: default off, explicit on, each falsy variant,
   case-insensitivity — mirror the `stream_chat` test block.
4. Live smoke (marked `live`): `decide()` against the plane with a
   short synthetic audio buffer (e.g. 0.5 s of silence and 0.5 s of a
   sine/noise burst — no file fixtures) and the plain VAD question
   "Is anyone speaking in this audio?". Assert: a decision returns,
   `p_true` in [0, 1], `wall_ms` recorded, silence vs burst separate
   meaningfully (silence low, burst higher — direction, not exact
   values; this mirrors the assessment's live probe: 0.004 vs 0.966).
5. Run the live smoke yourself with the plane up
   (`uv run pytest -m live -k jev`). Record the observed p_true pair
   and wall_ms in the final brief — PH2's harness expectations are
   set from this.

## Checklist

- [ ] Accessors default OFF, falsy convention, docstrings updated.
- [ ] Accessor tests green.
- [ ] Live smoke passes against the plane; numbers recorded in the
      final brief.
- [ ] Full suite green (`uv run pytest`); live markers still
      deselected by default.
- [ ] Final brief appended; discoveries filed to NOTES.md.
