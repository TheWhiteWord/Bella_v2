# PH3TSK1 — Jev turn-end decider module

Bella is a realtime voice assistant (repo `Bella/`, branch
`dev/turn-taking`). The turn-taking feature replaces the fixed
silence timer with Jev end-of-utterance decisions. PH1 built
`jev_client.decide`; PH2 measured the operating point. This task
builds the decider module that the recorder (PH3TSK2) will call.

**One task at a time.** Before starting, read `phases/NOTES.md`:
entries filed against this task, plus phase-level entries of PH3 and
every earlier phase. After finishing: suite green, final brief
appended below, discoveries filed to NOTES.md.

## Files

- `Bella/src/utility/turn_end_decider.py` — NEW. The decider module.
- `Bella/src/inference/jev_client.py` — READ. The decision transport;
  `decide(audio, question, decision_type="noul", timeout=0.5)` ->
  `JevDecision(p_true, wall_ms)`; errors RAISE, callers own the
  fallback policy (that policy lives HERE).
- `Bella/src/inference/config.py` — READ. `eou()` accessor exists.
- `Bella/tests/utility/test_turn_end_decider.py` — NEW. Unit tests.
- `Bella/tests/inference/mock_endpoint.py` — READ for reference; but
  for decider tests prefer monkeypatching `jev_client._post` (the
  transport seam, NOTES PH1TSK2) — the decider tests are about
  policy, not wire format.

## Directive

The decider owns the EOU decision policy, parameterized by the PH2
measured values (NOTES "PH2 (phase-level)"):

- Question: `"Has the speaker finished their current conversational
  turn?"`, decision_type `noul` (default), decide timeout: the
  client's 0.5 s default.
- Threshold: commit when `p_true >= 0.5` (module constant, PH2:
  sweep flat 0.3-0.7, midpoint chosen).
- Force ceiling: when the caller-reported silence reaches 5.0 s the
  decider force-commits WITHOUT a Jev query (never hang on a
  decision model; a 5 s silent stretch is a finished turn by any
  reasonable measure).
- Public shape: an async `should_commit(tail, silence_s)` returning
  a small result object with at least `commit: bool` and `source:
  "eou" | "eou-force"`, plus the decision's `p_true`/`wall_ms` when
  a query happened. The exact signature is yours, but PH3TSK2's
  recorder must be able to distinguish the three commit sources
  (`timer` is the recorder's own fallback, not the decider's).
- Trace: every Jev query emits `tracer.event("eou.query", p_true=...,
  wall_ms=..., threshold=...)` — mechanics live in the trace, never
  in the model's context. A force-commit emits its own trace marker
  with `source="eou-force"` and `silence_s` (no query fields).
- `jev_client.decide` failures propagate: this module does NOT catch
  them; the recorder's fallback policy (PH3TSK2) does. Keep the
  module thin — question, threshold, force ceiling, trace.

## Checklist

- [ ] Module written, constants named after their PH2 meaning
      (threshold, force ceiling), question text exact.
- [ ] `eou.query` traced per query; force-commit traced without
      query fields.
- [ ] Tests: commit at p >= threshold; hold at p < threshold
      (boundary values included); force-commit at silence >= 5.0 s
      without calling the client; p_true/wall_ms propagated;
      client exception propagates (recorder will catch it).
- [ ] Tests monkeypatch `jev_client._post` or `jev_client.decide` —
      no live endpoint, no mock server needed at this level.

## Final brief (to append when done)

_Record: what was done, files touched, test evidence, deviations
from this directive, discoveries for NOTES.md._
