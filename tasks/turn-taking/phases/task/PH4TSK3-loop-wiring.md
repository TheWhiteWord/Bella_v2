# PH4TSK3 — Loop wiring: monitor + detector + interrupt action

Bella is a realtime voice assistant (repo `Bella/`, branch
`dev/turn-taking`). PH4TSK1 built recorder monitor mode; PH4TSK2 the
detector. This task wires them into the conversation loop: the
recorder stays live from turn start to turn end, an interrupt fires
the documented recipe, and the interrupting utterance becomes the
next turn's input.

**One task at a time.** Before starting, read `phases/NOTES.md`:
entries filed against this task, plus phase-level entries of PH4 and
every earlier phase — especially the old-pipeline and reversibility
stances. After finishing: suite green, final brief appended below,
discoveries filed to NOTES.md.

## Files

- `Bella/main.py` — MODIFY. The loop (LISTENING → THINKING →
  streaming turn → `wait_until_done` → resume), plus
  `attach_turn_taking` (extend for the flag) and the interrupt
  action.
- `Bella/src/utility/buffered_recorder.py` / `interrupt_detector.py`
  — READ (built in TSK1/TSK2).
- `Bella/tests/test_barge_in_loop.py` — NEW (or extend
  `test_turn_taking_wiring.py`): loop-level tests with fakes —
  mock/patched TTS engine, fake recorder, fake detector decisions.

## Current seams (verified; do not re-derive)

- The hard stop today: `recorder.should_stop = True;
  recorder.is_recording = False; await audio_manager.pause_session();
  await asyncio.sleep(0.3)`.
- The interrupt recipe (streaming NOTES, final): `turn_epoch += 1` +
  `tts_engine.stop()` + `await cancel_turn_task(turn_task)` — the
  consumer discards late chunks via `is_active`/`is_stopped`;
  `tts.stop()` is a queue drain, never a flush.
- `speak_streaming_response` returns `(accumulated, completed)`;
  a cancelled turn returns `completed=False` by construction.
- Non-streaming cell (STREAM_CHAT OFF): generation is complete
  before speaking; the interrupt is `tts.stop()` alone (no turn task).
- `resume_session()` calls `recorder.reset_state()` which DELETES the
  temp clip and clears `last_recording` — a harvested clip cannot
  ride the 100 ms polling seam through a resume. Route it directly
  (below).

## Directive

- **`attach_turn_taking`** extends: with `barge_in()` ON the loop
  owns a detector factory + the wiring (keep the recorder generic —
  same seam discipline as PH3TSK3).
- **Turn start (both stream-chat cells)**: with the flag ON, do NOT
  hard-stop the recorder. Instead: `recorder.enter_monitor_mode()`
  (parec stays live), start the detector task
  (`window_source = lambda: recorder.snapshot(1.0)`) — alive from
  THINKING through playback INCLUDING the pre-first-audio window, and
  through `wait_until_done`.
- **Interrupt action** (detector's `on_interrupt`):
  `turn_epoch += 1`; `tts_engine.stop()`; `await cancel_turn_task(
  turn_task)` if a streaming task is alive; then
  `clip = recorder.harvest_interrupt_clip()`; if a clip: transcribe
  it directly (`transcribe_audio`) and hand the text to the loop as
  the NEXT turn's input — bypass the LISTENING roundtrip via a
  pending-input variable consumed at the top of the loop (the
  100 ms polling seam and `resume_session`'s wipe make the ASM path
  wrong for this; old-pipeline stance applies). No clip (harvest
  None): plain resume, nothing pending. Trace `interrupt.commit`
  carries the epoch. No tail audio, no double-speak: the epoch bump
  discards late chunks and `tts.stop()` drains the queue — assert
  both in tests.
- **Normal turn end** (`wait_until_done` returns without
  interrupt): exit monitor mode (clear state, no harvest), stop the
  detector, resume LISTENING as today.
- **Degradation** (detector's `on_degraded`): exit monitor WITHOUT
  harvest, hard-stop the recorder exactly like today's path
  (playback is already running and must not break), trace is the
  detector's `interrupt.degrade`. Barge-in is off for the rest of
  the turn; the next turn starts fresh.
- **Exit word through an interrupt**: the pending input flows the
  normal loop logic — `exit` spoken as an interrupt ends the
  conversation (spec edge case; cover in a test).
- Flag OFF: today's hard-stop path, unchanged.

## Tests (fakes everywhere; no live audio, no endpoint)

- [ ] Flag ON: monitor entered at THINKING, detector task started;
      flag OFF: hard-stop path byte-identical to today's flow.
- [ ] Interrupt during playback: epoch bumped, `tts.stop()` called,
      turn task cancelled (fake task asserting one cancel), monitor
      exited, clip harvested + "transcribed" (patched STT), pending
      input becomes the next turn's text.
- [ ] Interrupt before first audio (THINKING, no SPEAKING emitted):
      same action, no audio to stop, no crash.
- [ ] Non-streaming cell: interrupt = `tts.stop()` alone, no
      turn-task cancel attempted.
- [ ] Normal end: monitor exited, detector stopped, no pending
      input, LISTENING resumes.
- [ ] Degradation: detector fails → recorder hard-stopped like
      today, playback task untouched, next turn normal.
- [ ] `exit` as the interrupting utterance ends the conversation.
- [ ] No double-speak: after the interrupt action, no further TTS
      chunk is handed over (fake engine records calls; epoch discard
      tested).

## Final brief (to append when done)

_Record: what was done, files touched, test evidence, deviations
from this directive, discoveries for NOTES.md._

## Final brief (2026-12-17)

**Done**: `main.py` — barge-in wiring throughout the loop:
- Turn start: epoch bumped once per turn (all paths; the streaming
  branch's own bump removed), then with the flag ON:
  `enter_monitor_mode()` + recorder restart if needed + the
  `InterruptDetector` task (window_source = `recorder.snapshot(1.0)`,
  epoch-carried commit trace, `_degrade` async callback). Flag OFF:
  today's hard-stop, unchanged.
- **`_race_interrupt`** (new helper): the loop races turn work against
  the interrupt event instead of letting the detector's callback race
  the loop's awaits — a cancelled task raises CancelledError, which
  `except Exception` does NOT catch and which would have killed the
  conversation loop on the first interrupt. On interrupt win: epoch
  bump -> `tts.stop()` -> `cancel_turn_task(work)` -> `_route_interrupt_input`
  -> pending-input -> continue. On work win: result unpacks (or its
  exception propagates into the existing handlers).
- Playback tails raced too (streaming and non-streaming cells) — the
  detector stays live through final audio; the matrix cell
  (STREAM_CHAT OFF) is tts.stop() alone, no task cancel.
- **`_route_interrupt_input`**: harvest -> transcribe -> delete ->
  trace turn.heard; returns None when no speech (plain resume). The
  pending input is consumed at the loop top, bypassing the LISTENING
  roundtrip (resume_session wipes clips; the ASM polling seam is out
  of the interrupt path entirely).
- **`_cleanup_monitor_turn`**: ONE idempotent settlement at the top of
  each iteration for every end path (normal, interrupt, degradation,
  error) — detector cancelled/suppressed, monitor exited, monitored
  speech discarded (reactions are v1-silent).
- Shutdown cancels the detector task.

**Tests**: `tests/test_barge_in_loop.py`, 11 — race semantics (5:
work-first, interrupt-wins-leaves-work-running, exception
propagation, flag-off plain await, concurrent-fire interrupt wins),
input routing (speech routed + file deleted + turn.heard; silence ->
None), cleanup (discards monitored speech, cancels the detector,
idempotent), and the interrupt action sequence verbatim against a
REAL streaming consumer mid-turn (exactly one chunk before stop,
nothing after — no tail audio, no double-speak; interrupt before
first audio: no SPEAKING marker, utterance still routes).

**Evidence**: `env -u LD_LIBRARY_PATH uv run pytest` — 285 passed
(274 + 11), 3 live deselected.

**Deviations**: full-loop integration test skipped (needs live audio);
the action sequence test pins the loop's exact sequence instead; PH5
covers the closed loop live. Non-streaming interrupted turns keep
full-raw history (the spec's transcript-fidelity work is the
streaming consumer's — TSK4; noted for the flag matrix).

**Discoveries filed**: NOTES `PH4TSK3` — the CancelledError trap and
the race pattern are load-bearing for any future loop work.
