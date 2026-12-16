# PH4TSK4 — Transcript fidelity: heard-only on interrupt

Bella is a realtime voice assistant (repo `Bella/`, branch
`dev/turn-taking`). Binding principle 2: history records what was
HEARD, not what was generated. Today `speak_streaming_response`
appends the raw accumulated text (all deltas, spoken or not) to
history in `finally`. On an interrupted turn the unspoken remainder
must NOT reach the model — the assistant entry becomes the chunks
handed to TTS before the interrupt; the remainder goes to the tracer.

**One task at a time.** Before starting, read `phases/NOTES.md`:
entries filed against this task, plus phase-level entries of PH4 and
every earlier phase. After finishing: suite green, final brief
appended below, discoveries filed to NOTES.md.

## Files

- `Bella/main.py` — MODIFY. `speak_streaming_response` only: the
  `speak_chunk` closure and the `finally` history append. The loop is
  PH4TSK3's; do not touch it.
- `Bella/tests/test_transcript_fidelity.py` — NEW (or extend
  `test_streaming_turn.py`, whose fake-delta patterns already exist
  there — reuse them).

## Current seams (verified; do not re-derive)

- `speak_chunk(chunk)`: cleans the chunk, hands it to
  `tts_engine.generate_speech(cleaned, stream=True)`, returns False
  when `tts_engine.is_stopped or not is_active()` — the interrupt's
  two arrival faces (stop flag before a handover; epoch bump).
- History append (in `finally`): `history.append(user_input)`;
  `history.append(accumulated)` — exactly once, on normal end, error,
  and cancellation.
- The loop formats history by INDEX PARITY (`user` if `i % 2 == 0`)
  — the assistant entry must never be OMITTED, or every later turn's
  roles flip. An empty-string entry is correct for a turn
  interrupted before any audio.
- History is capped by the loop (`conversation_history[-10:]`).
- Deliberate consequence (spec, accepted): after interrupt +
  digression + "continue", the continuation is REBUILT from the cut
  point — the model cannot resume text it never said aloud. Do not
  "fix" this by feeding the remainder.

## Directive

- Track `spoken` alongside `accumulated`: every chunk actually
  handed to TTS (the cleaned text — that is what the user heard)
  appends to `spoken`; chunks dropped by cleaning (empty after
  `clean_response_for_tts`) do not.
- On exit, decide the assistant entry:
  - normal/error end → `accumulated` (today's raw semantics,
    unchanged);
  - interrupted (the consumer learns it the same way it learns to
    stop: `not is_active()` after the loop, or the cancellation
    path) → `spoken`.
- Trace the unheard remainder: `tracer.event("turn.remainder",
  text=<accumulated beyond spoken>)` — present in the trace, never
  in the model's context. Emit it only when there IS a remainder
  (interrupted turns with no unheard tail stay clean). Mechanics
  live in the trace (tracer module), not the transcript.
- No tags, no markers, cut mid-flow at chunk granularity — a small
  model reads cut-off dialogue natively (spec).
- Interrupted before first audio: entry is the empty string
  (alternation preserved); the full accumulated text is the traced
  remainder.

## Tests (fake deltas + fake TTS, patterns from test_streaming_turn.py)

- [ ] Normal turn: history assistant entry == full accumulated
      text (raw, not chunk-concatenated) — today's semantics pinned.
- [ ] Interrupted mid-stream (is_active flips false after k chunks):
      entry == concatenation of exactly the chunks handed to TTS,
      cut at chunk granularity, no tags; the remainder (deltas
      after the last spoken chunk) absent from history and present
      in a `turn.remainder` trace event.
- [ ] Interrupted before any chunk: empty-string entry,
      user/assistant alternation preserved for the NEXT turn
      (format a history of [user, "", user] and assert roles).
- [ ] History appended exactly once on the interrupt path (no
      double-append between the return and the finally).
- [ ] A chunk that cleans to nothing is neither spoken nor in
      `spoken`.

## Final brief (to append when done)

_Record: what was done, files touched, test evidence, deviations
from this directive, discoveries for NOTES.md._
