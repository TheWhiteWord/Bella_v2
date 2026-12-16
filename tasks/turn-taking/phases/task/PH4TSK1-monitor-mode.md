# PH4TSK1 — Recorder monitor mode

Bella is a realtime voice assistant (repo `Bella/`, branch
`dev/turn-taking`). Today the loop hard-stops the recorder at
THINKING (`recorder.should_stop = True; is_recording = False;
pause_session()`), so the user cannot interrupt. This task gives the
recorder a MONITOR mode: keep capturing, suppress the turn pipeline,
bound the buffer, and harvest the interrupting speech on exit.

**One task at a time.** Before starting, read `phases/NOTES.md`:
entries filed against this task, plus phase-level entries of PH4 and
every earlier phase — especially the old-pipeline policy and the
reversibility stance. After finishing: suite green, final brief
appended below, discoveries filed to NOTES.md.

## Files

- `Bella/src/utility/buffered_recorder.py` — MODIFY. Monitor mode
  lives beside the EOU candidate policy (PH3TSK2); read that code
  first — the two must not fight over the same state.
- `Bella/tests/utility/test_monitor_recorder.py` — NEW. Synthetic
  frames, `FakeVad` pattern from `tests/utility/test_buffered_recorder.py`.
- `Bella/src/utility/audio_session_manager.py` — READ for context;
  this task does NOT need to change it (wiring is PH4TSK3's call).

## Current seams (verified; do not re-derive)

- `_process_audio_chunk` (sync): VAD per 30 ms frame; voice debounce
  (10 frames); silence tracking + EOU candidates after
  `voice_detected`; frames appended to `recording_buffer`.
- `_tail_snapshot()` (PH3TSK2) concatenates the last
  `eou_tail_seconds` — the window-snapshot shape already exists.
- `_save_audio_file` trims `recording_buffer` to speech boundaries
  (`speech_start_idx` pre-roll 0.5 s, `last_voice_idx` post-roll
  0.3 s) and writes the WAV to `last_recording` via temp file.
- `reset_state()` DELETES the temp file and clears `last_recording`
  unless `preserve_temp` — anything that hands a clip across a
  reset must preserve it.

## Directive

- **`enter_monitor_mode()`**: clears `recording_buffer` and all
  turn state, sets `monitor_mode = True`, KEEPS parec and the
  processing task alive. The buffer starts fresh so pre-turn speech
  cannot leak into an interrupt clip.
- **Suppressed while monitoring** (in `_process_audio_chunk`): no
  voice→turn pipeline (no debounce→`voice_detected` turn logic, no
  silence timeout, no `should_stop`, no EOU candidates/decider —
  the interrupt detector owns interpretation). KEPT: VAD per frame
  and speech-boundary tracking (`speech_start_idx`,
  `last_voice_idx`) over the monitor buffer — the harvest needs
  them.
- **Bounded buffer**: while monitoring, trim `recording_buffer` to
  a rolling bound of **5 s** (covers the trigger latency — 3 windows
  x 0.5 s hop — plus margin for the utterance start; the detector
  only needs the last 1.0 s at each poll, the harvest needs the
  utterance's beginning). Boundary indices shift when the buffer is
  trimmed — handle it.
- **`snapshot(seconds) -> np.ndarray`**: last N seconds of the
  buffer, concatenated int16 — generalize `_tail_snapshot` rather
  than duplicating it.
- **`harvest_interrupt_clip() -> Optional[str]`**: exit monitor
  mode; if speech was detected in the monitor buffer, trim to
  speech boundaries (same pre/post-roll as `_save_audio_file`),
  write the WAV, return its path (the LOOP routes it — do not set
  `last_recording` here; `reset_state`/`resume_session` wipe it and
  PH4TSK3 bypasses the polling seam anyway). No speech → return
  None, state fully reset either way. The clip must SURVIVE this
  call (preserve the temp file; the caller owns its lifecycle).
- Monitor mode composes with the EOU decider: whatever mode the
  recorder is in, the two paths stay mutually exclusive (a monitor
  session never raises EOU candidates).

## Tests (synthetic frames; no live audio)

- [ ] Monitor keeps capturing: frames appended while `monitor_mode`
      is on even with `should_stop` semantics untouched.
- [ ] Suppression: voice + silence past every threshold produces NO
      `should_stop`, NO clip commit, NO EOU candidate (with a decider
      attached — assert it is never called).
- [ ] Buffer bound: 10 s of frames in monitor mode → buffer holds
      only the last 5 s; boundary tracking still correct.
- [ ] `snapshot(1.0)` returns exactly the last 1 s; short buffer
      returns the whole buffer.
- [ ] Harvest with speech: voice frames then `harvest_interrupt_clip`
      → WAV exists, trimmed to speech + rolls, monitor_mode False,
      buffer cleared, path returned and still readable on disk.
- [ ] Harvest with no speech → None, state reset.
- [ ] Enter/exit monitor mode repeatedly: no state leakage between
      monitor sessions (streaks, boundaries, buffer).
- [ ] Flag-off regression: without monitor mode, all existing
      recorder tests (EOU + trimming) unchanged and green.

## Final brief (to append when done)

_Record: what was done, files touched, test evidence, deviations
from this directive, discoveries for NOTES.md._

## Final brief (2026-12-17)

**Done**: `buffered_recorder.py` — `enter_monitor_mode()` (fresh
buffer + turn state, parec untouched), a monitor branch at the top of
`_process_audio_chunk` (capture + speech-boundary tracking ONLY — no
debounce/turn pipeline, no silence timeout, no EOU candidates; early
return keeps every other path byte-identical), `_trim_monitor_buffer()`
(5 s bound, boundary indices shifted with the trim),
`snapshot(seconds)` (generalized; `_tail_snapshot` now delegates to
it), `harvest_interrupt_clip()` (speech + rolls trim, shared
normalization, WAV to a caller-owned temp path — NOT last_recording,
which session resets wipe; `interrupt.clip` traced). Extracted
`_normalize_int16` shared by the normal clip save.

**Tests**: `tests/utility/test_monitor_recorder.py`, 13 tests —
suppression (no should_stop/candidates/decider calls past every
threshold), boundary tracking, 5 s bound with index shift, snapshot
shapes (1 s / short / empty), harvest with and without speech, no
leakage between monitor sessions, flag-off spot re-run, reset clears
monitor mode.

**Evidence**: `env -u LD_LIBRARY_PATH uv run pytest` — 264 passed
(251 + 13), 3 live deselected.

**Deviations**: none.

**Discoveries filed**: NOTES `PH4TSK1` — harvest returns a
caller-owned path (the loop must delete it after transcription;
last_recording is wiped by resume_session per PH4TSK3's directive);
monitor mode never sets voice_detected, so a parec death mid-monitor
does not auto-save (harmless, noted).
