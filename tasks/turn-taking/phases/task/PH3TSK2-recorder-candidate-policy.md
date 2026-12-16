# PH3TSK2 — Recorder candidate policy + commit trace

Bella is a realtime voice assistant (repo `Bella/`, branch
`dev/turn-taking`). The recorder (`buffered_recorder.py`) today
commits a turn when silence after voice reaches
`BELLA_TURN_SILENCE` (1.5 s). This task adds the Jev-decider hook:
the COMMIT decision is delegated when a decider is attached, with the
fixed timer as the byte-for-byte fallback. The loop does not change
in this task — only the recorder's internal commit logic and trace.

**One task at a time.** Before starting, read `phases/NOTES.md`:
entries filed against this task, plus phase-level entries of PH3 and
every earlier phase. After finishing: suite green, final brief
appended below, discoveries filed to NOTES.md.

## Files

- `Bella/src/utility/buffered_recorder.py` — MODIFY. The hook and
  candidate state machine live here.
- `Bella/src/utility/turn_end_decider.py` — READ. Built in PH3TSK1;
  its `should_commit` is what this recorder calls.
- `Bella/src/utility/tracer.py` — READ. `tracer.event` /
  `tracer.timed`; the module-level `tracer` is already imported.
- `Bella/tests/utility/test_buffered_recorder.py` — MODIFY/EXTEND.
  Existing patterns: `FakeVad` frames, `feed_frames` helper driving
  `_process_audio_chunk` directly, env monkeypatching.
- `Bella/tests/utility/test_eou_recorder.py` — NEW (or extend the
  existing file; your call, keep both green).

## Current seams (verified, do not re-derive)

- `_process_audio_chunk` (sync) runs the VAD, debounces voice (10
  frames), tracks `silence_start_time` after voice, and sets
  `should_stop = True` at `silence_timeout`.
- `_process_audio_stream` (async) reads parec stdout in 30 ms
  frames, calls `_process_audio_chunk`, checks `should_stop` each
  iteration; its `finally` calls `stop_recording()` when
  `voice_detected` — the commit path is `should_stop` -> loop exit
  -> `stop_recording` -> `_save_audio_file` (speech + pre/post roll
  trim) -> `last_recording`.
- `recording_buffer` is a list of 480-sample int16 numpy arrays
  (30 ms each); the tail snapshot is a `np.concatenate` of the last
  ~267 frames (8 s, PH2's tail length).
- `main.py` sets `recorder.should_stop = True` externally on turn
  transitions — that is NOT a turn commit and must not emit the
  commit trace.

## Directive

- **Hook**: optional attribute `turn_end_decider = None`. When
  `None`, every byte of today's behavior is unchanged — flag OFF
  never attaches one (PH3TSK3 wires that).
- **Candidate policy** (decider attached): after `voice_detected`,
  at **0.4 s** of continuous silence the sync chunk code raises a
  candidate flag (do NOT set `should_stop`). The async loop, seeing
  the flag, snapshots the last **8 s** of the buffer, computes
  `silence_s`, and awaits `should_commit(tail, silence_s)`.
  While a decider is attached and healthy, the fixed
  `silence_timeout` check is SUSPENDED for this turn.
- **Poll pacing**: on a hold decision the candidate clears and
  re-raises at each further 0.4 s of continued silence (0.8, 1.2, ...
  — the silence clock keeps running regardless of decision speed).
  A decision slower than the pace is a no-op for that poll: the loop
  consumes the next candidate when it gets there; never queue
  pending decisions. New voice resets silence tracking (existing
  code) AND clears candidate state.
- **Commit**: decider says commit -> `should_stop = True` (same stop
  path as today) and trace `tracer.event("turn.commit",
  source=<decider's source>, silence_ms=...)`. Force commits trace
  `source="eou-force"`.
- **Fallback**: decider raises (unreachable, timeout, bad schema) ->
  this turn switches to timer mode: candidate state cleared, the
  `silence_timeout` check re-armed, traced (a failure marker, then
  the eventual commit traces `source="timer"`). One failure = timer
  for the rest of the turn; the next turn starts fresh. No retry
  storms, no hangs.
- **Timer commits**: when the timer fires (flag OFF, or fallback
  mode), trace `turn.commit` with `source="timer"` and
  `silence_ms`. The trace is additive; flag OFF behavior must be
  byte-identical to main, trace events included in the commit-path
  sense (existing tests must pass unchanged).
- Keep the decider await OFF the audio-feeding path: while awaiting
  a decision the loop must not stall frame consumption decisions
  beyond the natural read pattern — a decision in flight when the
  user resumes speaking is simply discarded (voice resets state).

## Tests (synthetic frames, FakeVad pattern; no live audio)

- [ ] Flag-off byte-identity: no decider attached -> silence at
      `BELLA_TURN_SILENCE` commits exactly as today (all existing
      recorder tests unchanged and green).
- [ ] Candidate raised at 0.4 s silence; NOT raised below it.
- [ ] Decider returns commit -> `should_stop` set, `turn.commit`
      traced with the decider's source and silence_ms.
- [ ] Hold -> listening continues; candidate re-raises at the next
      0.4 s boundary; user speech mid-hold clears the candidate and
      the decider is not called again until the next silence.
- [ ] Force ceiling: continued silence reaching 5 s commits with
      `source="eou-force"` (decider-side, but assert the recorder
      passes the right `silence_s` and honors the result).
- [ ] Decider raises -> timer mode for that turn: the 1.5 s timer
      commits, `source="timer"` traced; the decider is not called
      again that turn.
- [ ] `turn.commit` NOT emitted for external `should_stop` (loop
      turn transitions).
- [ ] Tail snapshot: exactly the last 8 s handed to the decider
      (a short buffer hands the whole buffer).

## Final brief (to append when done)

_Record: what was done, files touched, test evidence, deviations
from this directive, discoveries for NOTES.md._
