# PH4TSK2 — Jev interrupt detector

Bella is a realtime voice assistant (repo `Bella/`, branch
`dev/turn-taking`). The recorder gains monitor mode in PH4TSK1; this
task builds the detector that interprets those windows: a state
machine over Jev decisions that separates a real interruption from a
listening reaction ("aah funny", laughs) — the class PH2 measured.

**One task at a time.** Before starting, read `phases/NOTES.md`:
entries filed against this task, plus phase-level entries of PH4 and
every earlier phase. After finishing: suite green, final brief
appended below, discoveries filed to NOTES.md.

## Files

- `Bella/src/utility/interrupt_detector.py` — NEW.
- `Bella/src/inference/jev_client.py` — READ. Same transport as the
  EOU decider; errors RAISE, callers own the fallback.
- `Bella/src/utility/turn_end_decider.py` — READ as the sibling
  pattern (PH3TSK1): thin policy module, PH2 constants, trace per
  query, no error catching.
- `Bella/tests/utility/test_interrupt_detector.py` — NEW. Monkeypatch
  `jev_client.decide` (NOTES PH3TSK1: attribute lookup at call time).

## Measured operating point (PH2, binding — spike-c-evaluation.md)

Question: `"Is the speaker trying to interrupt and take the turn?"`.
Window **1.0 s**, hop **0.5 s**, threshold **p >= 0.6**, **3
consecutive windows**. Known recorded costs at this point: reactions
2/9 takes, interrupts 5/7, median delay 1.17 s. The plain-VAD
question must NOT drive the trigger (PH2: presence-only fires on
9/9 reactions); it MAY be logged as a debug trace field if useful.

## Directive

- **`InterruptDetector`** owns the poll loop as an asyncio task:
  `async def run(window_source, on_interrupt, is_active)` where
  `window_source() -> np.ndarray` yields the current 1.0 s snapshot,
  `on_interrupt()` is the loop's action (PH4TSK3 wires it), and
  `is_active()` ends the task when the turn is over (normal end,
  shutdown, or the interrupt itself).
- Every **0.5 s hop**: snapshot, `jev_client.decide(window,
  INTERRUPT_QUESTION)`, trace `interrupt.detect` (p_true, window_s).
  p >= 0.6 increments the streak; below resets it; streak >= 3 →
  trace `interrupt.commit` (detector_model="jev") and call
  `on_interrupt()` exactly once, then stop.
- **No queue, no drift**: a Jev decision slower than the hop is a
  skipped poll (the next hop snapshots fresh audio), never a backlog.
  Use `asyncio.sleep`-based pacing that re-checks `is_active()`.
- **Error policy is the detector's ONE catch**: a failing
  `decide` (unreachable, timeout, bad schema) must not kill the
  playback turn. On the first failure: trace `interrupt.degrade`
  (error field), call a `on_degraded()` callback if provided (the
  loop re-pauses the recorder, spec's degradation story), stop the
  task. One failure per turn — no retry storms (same discipline as
  the EOU fallback, NOTES PH3TSK2).
- Silence windows (nobody speaking) score low — the streak resets;
  no special-casing needed beyond the threshold.
- Constants named after their PH2 meaning; the question text exact.

## Tests (fake decisions; no endpoint, no audio)

- [ ] Streak semantics: p 0.6 at the boundary counts; 0.59 resets;
      3 consecutive above threshold trigger exactly once;
      2-above-1-below-2-above does NOT trigger.
- [ ] Hop pacing: polls at ~0.5 s intervals; `is_active()` false
      stops the task promptly mid-streak.
- [ ] `interrupt.detect` traced per poll with p_true + window_s;
      `interrupt.commit` traced once on trigger with the detector
      model.
- [ ] Degradation: first `decide` failure → `interrupt.degrade`
      traced, `on_degraded` called, task stops, no further polls.
- [ ] Slow decision (slower than the hop): no backlog — next poll
      is fresh; streak uses only completed decisions.
- [ ] The exact question text reaches `jev_client.decide`; window
      audio passed through unmodified.

## Final brief (to append when done)

_Record: what was done, files touched, test evidence, deviations
from this directive, discoveries for NOTES.md._

## Final brief (2026-12-17)

**Done**: `src/utility/interrupt_detector.py` — `InterruptDetector.
run(window_source, on_interrupt, is_active, on_degraded, epoch)` as
the per-turn asyncio task: sleep(0.5 s hop) -> snapshot(1.0 s window)
-> `jev_client.decide(window, turn-seeking question)`; streak resets
below p 0.6, trigger at 3 consecutive; `interrupt.detect` traced per
poll (p_true, window_s, streak — the streak field is a Fish-survey
telemetry addition), `interrupt.commit` traced once with epoch +
detector_model. Callbacks may be sync or async (`_maybe_await`). The
ONE catch is here (unlike the EOU decider): first `decide` failure ->
`interrupt.degrade` traced + `on_degraded()` + task stops — a playback
turn must never break on a dead detector. Slow decisions skip ahead
(pacing drifts, nothing queues).

**Tests**: `tests/utility/test_interrupt_detector.py`, 10 tests —
inclusive threshold boundary, 3-consecutive trigger (exactly 3
decisions), reset-on-below, is_active stop mid-streak, per-poll trace
with after-poll streak semantics, commit trace fields, exact question
+ window passthrough, one-shot degradation (no retry), slow-decision
skip-not-backlog. HOP_SECONDS patched to 0.01 for speed.

**Evidence**: `env -u LD_LIBRARY_PATH uv run pytest` — 274 passed
(264 + 10), 3 live deselected.

**Deviations**: `interrupt.detect` gained a `streak` field beyond the
directive's p_true/window_s (Fish-survey rule-pattern telemetry; PH5
panel renders it). Streak in the trace is AFTER-poll (the count this
poll produced).

**Discoveries filed**: NOTES `PH4TSK2` — the catch asymmetry with the
EOU decider is deliberate; first-run test bug (fake never installed)
sent ~30 real silence decisions to the live plane before the
monkeypatch landed — harmless (cls on zeros) but a reminder that
un-patched fakes in this suite reach the real endpoint.
