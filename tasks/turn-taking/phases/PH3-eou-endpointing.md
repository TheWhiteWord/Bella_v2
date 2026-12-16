# PH3 — Stage 2: Jev EOU endpointing

Part of `tasks/turn-taking/plan.md` (PH3); spec design piece 2. This
file lists the phase's tasks in general — detailed directives live in
the task files under `task/`.

**Why now**: PH2 measured Jev EOU on the real corpus: 1/9 premature
cuts vs the fixed timer's 8/9, turn-end delay 0.4 s vs 1.5 s,
threshold sweep flat 0.3-0.7. The parameters below are measured
(`research/spike-c-evaluation.md`), not proposals.

**Scope**: flag `BELLA_EOU` (accessor `config.eou()`, default OFF).
The recorder keeps its webrtcvad boundaries; the COMMIT decision is
delegated to a Jev-backed decider. The loop does not change shape —
`start_session()` still returns when the recorder commits; only WHAT
decided differs. Barge-in (PH4) is NOT in this phase.

**Measured parameters (PH2, binding)**: EOU threshold **0.5**;
candidate delay **0.4 s**; poll interval **0.4 s**; force ceiling
**5 s**; decision tail **8 s**; commit sources `timer | eou |
eou-force`. Cold Jev (2.4 s load) exceeds the 0.5 s decide timeout —
a cold decision is a timeout -> timer fallback, never a crash;
`warm_models` warms Jev so this only happens after eviction.

**Fallback discipline**: flag OFF, decider absent, endpoint
unreachable, or decision timeout -> the fixed `BELLA_TURN_SILENCE`
timer exactly as today. Flag OFF is byte-for-byte today's recorder.

## Tasks (in order)

- [ ] **PH3TSK1 — Jev turn-end decider module**:
  `Bella/src/utility/turn_end_decider.py` wrapping `jev_client.decide`
  with the measured threshold, force ceiling, question, and tail
  handling; `eou.query` tracing; unit tests against a mocked client.
- [ ] **PH3TSK2 — recorder candidate policy + commit trace**:
  `buffered_recorder.py` grows the `turn_end_decider` hook and the
  candidate state machine (candidate at 0.4 s, poll every 0.4 s,
  commit / hold / force, fallback to timer on decider failure);
  `turn.commit` trace with source + silence_ms; flag-off
  byte-identity tests.
- [ ] **PH3TSK3 — loop wiring + Jev warmup**: `main.py` attaches the
  decider when `eou()` is ON; `warm_models` warms Jev when either
  flag is ON; full suite green.

## Phase exit criteria

- EOU turns commit on Jev decisions, offline-tested with synthetic
  frames and fake deciders (no live audio needed in the suite).
- Every commit path traces `turn.commit` with its source; every Jev
  query traces `eou.query`.
- Flag OFF: recorder and loop behavior identical to main (regression
  tests, not spot-checks).
- Decider failure (unreachable/timeout) falls back to the fixed
  timer, traced, no hang.
- Full app suite green (`uv run pytest`).
