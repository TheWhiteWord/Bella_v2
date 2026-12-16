# PH3TSK3 — Loop wiring + Jev warmup

Bella is a realtime voice assistant (repo `Bella/`, branch
`dev/turn-taking`). PH3TSK1 built the decider module; PH3TSK2 gave
the recorder its candidate policy and commit trace. This task wires
them into the running app: the decider is attached when the flag is
ON, Jev is warmed at startup, and the full suite stays green. The
loop's shape does not change.

**One task at a time.** Before starting, read `phases/NOTES.md`:
entries filed against this task, plus phase-level entries of PH3 and
every earlier phase. After finishing: suite green, final brief
appended below, discoveries filed to NOTES.md.

## Files

- `Bella/main.py` — MODIFY. Recorder creation (line ~382,
  `recorder = BufferedRecorder()`), `warm_models` (line ~131).
- `Bella/src/inference/config.py` — READ. `eou()`, `barge_in()`.
- `Bella/src/inference/jev_client.py` — READ. A warmup is a real
  `decide` call; PH1's live smoke showed a cold Jev takes 2.4 s
  against the 0.5 s decide timeout — warming is required, not
  polite (NOTES PH1TSK3).
- `Bella/tests/` — the suite must stay green; add wiring tests only
  where the seam is testable offline (decider attached iff `eou()`
  truthy; warmup call conditional on the flags).

## Directive

- **Attach**: when `config.eou()` is truthy, attach a decider
  instance to the recorder right after creation, before
  `create_audio_stream`. When OFF, attach nothing — the recorder
  must not import config or the decider itself (the hook stays
  generic; PH4's monitor mode will reuse this wiring seam).
- **Warmup**: `warm_models` gains a Jev warmup alongside the
  existing `timed_warmup` calls, run when `eou() OR barge_in()` is
  truthy (both accessors exist; `barge_in()` defaults OFF so this
  costs nothing today and PH4 will not need to touch `warm_models`).
  A warmup is one real `decide` on a short silent WAV (the STT
  warmup's temp-file pattern is right there) — the goal is the model
  load, not the answer. Jev's decide timeout (0.5 s) is SHORTER than
  its cold load (2.4 s): the warmup call itself may time out while
  still triggering the load; tolerate that (catch, log, continue —
  the load continues server-side; a later live decision lands warm).
- Do not change the loop's LISTENING/THINKING/SPEAKING flow. The
  only main.py changes are the attach line and the warmup block.
- Config docstring: `Bella/src/inference/config.py` already documents
  `eou()`/`barge_in()` (PH1TSK3) — no `.env.example` or README rows
  in this task; those are PH5 (docs move at acceptance, per plan).

## Checklist

- [ ] Decider attached iff `eou()` truthy; OFF path attaches
      nothing (assert in a test via monkeypatched env).
- [ ] Jev warmup runs iff `eou() or barge_in()`; warmup failure
      (timeout on cold load) does not crash startup.
- [ ] `uv run pytest` full suite green; `env -u LD_LIBRARY_PATH uv
      run pytest -m live` unchanged (no new live tests required in
      this phase — live verification is PH5).
- [ ] Manual smoke optional but welcome: `BELLA_EOU=1` with the
      plane up, one spoken turn, `turn.commit` in the trace —
      record the result in the final brief if performed.

## Final brief (to append when done)

_Record: what was done, files touched, test evidence, deviations
from this directive, discoveries for NOTES.md._
