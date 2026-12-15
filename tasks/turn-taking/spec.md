# Spec: Turn-taking — Jev endpointing + barge-in (roadmap priority 3)

Status: APPROVED 2026-12-16 — builds on the approved approach assessment
(`approach-assessment.md`, cited [A]) and the verified Jev route survey
(`research/jev-http-route-survey.md`, cited [J]). Findings were measured
live against the running plane, not inferred. The streaming feature's
seams (`tasks/streaming/`) are implemented and green — this feature
consumes them.

## Problem

Two robotic behaviors, both rooted in the recorder:

1. **Endpointing is a fixed timer.** After the user stops speaking,
   `BELLA_TURN_SILENCE` (default 1.5 s) of hard silence ends the turn
   (`buffered_recorder.py:_process_audio_chunk`). Every pause longer
   than 1.5 s is treated as a turn end: thinking-aloud users get cut
   off mid-sentence, and every finished turn pays a flat 1.5 s robot
   pause before Bella reacts.
2. **No barge-in.** While Bella thinks or speaks, the recorder is fully
   stopped (`main.py` loop: `recorder.should_stop = True` +
   `pause_session()`). The user cannot interrupt a wrong or long answer;
   they must wait for playback to finish.

## Goal

- **Stage 2 (endpointing)**: replace the fixed silence timer with
  Qwen-Audio-Jev-Tiny end-of-utterance decisions over the user's audio
  — prosody + content, not just silence length. Turn commits when the
  speaker has actually finished; thinking-pauses hold; finished turns
  commit fast.
- **Stage 1 (barge-in)**: keep the microphone live while Bella speaks;
  when the user starts speaking, stop playback, discard the unspoken
  remainder, and route the interrupting utterance as the next turn.

One model for both: Jev-Tiny, already served on the plane, verified GO
on transport and latency [A]. Stage order: **stage 2 first** (fully GO
pattern, the same evaluation corpus also gates stage 1), stage 1 after
its accuracy gate is measured.

## Non-goals (unchanged)

- No AEC / speaker-echo path: headset-first product decision [A].
- No backchannels (roadmap stage 3, optional): out of scope.
- webrtcvad stays the LISTENING-path boundary detector (speech start,
  silence tracking, clip trimming). Jev only answers decision
  questions; it does not replace the frame-level VAD.
- No change to STT, TTS, chunking, or the chat pipeline.
- **No mechanics enter the model's context** (binding agent-awareness
  principles, roadmap): the persona and the transcript are the model's
  entire world. Interrupts and endpointing are infrastructure, visible
  only in the trace panel.
- No livekit turn-detector (text-based, second runtime — cut in [A]).

## Current behavior (verified against code)

- `Bella/src/utility/buffered_recorder.py` — parec subprocess at
  16 kHz mono, 30 ms frames; `webrtcvad.Vad(3)` per frame; voice
  debounced at 10 frames (300 ms); silence tracked after voice; at
  `silence_timeout` (BELLA_TURN_SILENCE, 1.5 s) `should_stop = True`.
  Clip trimmed to speech + 0.5 s pre-roll / 0.3 s post-roll; saved WAV
  handed to the session manager via `last_recording`.
- `Bella/src/utility/audio_session_manager.py` — polls
  `recorder.last_recording` every 100 ms, transcribes, returns the clip
  text; `start_session()` is what the loop awaits while the user speaks.
- `Bella/main.py` loop — LISTENING -> (turn) -> pause recorder ->
  THINKING -> streaming consumer (`speak_streaming_response`) ->
  `wait_until_done()` -> resume. Turn epoch + `cancel_turn_task`
  (500 ms ceiling) already exist; the interrupt caller recipe is
  documented in the streaming NOTES: `turn_epoch += 1` +
  `tts_engine.stop()` + `await cancel_turn_task(turn_task)`.
- Plane: `qwen_audio_jev` registered in llama-swap (Q8, ~1400 MiB,
  evict_cost 20, quartet co-residency 10350 <= 15500 confirmed live).
  Route: `POST :8080/upstream/qwen_audio_jev/v1/tasks/run`, top-level
  `"model": "qwen_audio_jev"` required, `request.audio_base64` = raw
  base64 WAV (no data: URI), `request.text` = the question,
  `options.decision_type: "noul"`; options values arrive as STRINGS;
  response `custom_schema_output.answers[q1].noul` = P(true),
  `timing.wall_ms` [A][J].
- Measured on this plane [A]: cls warm ~14-21 ms; under quartet load
  (streaming chat + TTS live) median 28 ms, p95 36 ms, max 52 ms
  (n=2902); cold load 2.4 s one-time. VAD discrimination live:
  P(true) 0.966 speech vs 0.004 silence; EOU on a complete utterance:
  P(finished) 0.952.

## Proposed design

### Piece 0 — Jev decision client (shared by both stages)

`src/inference/jev_client.py`, following the module conventions of
`remote_tts.py` / `remote_stt.py`:

- `async decide(audio: bytes | np.ndarray(int16 mono 16k), question: str,
  decision_type: str = "noul", timeout: float = 0.5) -> JevDecision`
  where `JevDecision` carries `p_true` and `wall_ms`.
- Encodes WAV, base64s it (no data: URI), POSTs via the plane route with
  the top-level model key, parses `answers[q1].noul`.
- Errors raise; callers implement their own fallback policy. Per-call
  HTTP client created and closed per request (same discipline as
  `generate_stream`'s clients) — decisions are occasional, not hot.
- Config accessors in `src/inference/config.py` beside the existing
  ones: `eou()` and `barge_in()` reading `BELLA_EOU` / `BELLA_BARGE_IN`
  (truthy convention, documented in the module docstring).
- Offline tests: extend `tests/inference/mock_endpoint.py` with a
  `/v1/tasks/run` route (controllable `p_true`, recorded requests),
  same pattern as the chat route added for streaming.

### Piece 1 — Spike C: real-audio evaluation (gates both stages)

A measurement phase BEFORE any loop integration, producing
`research/spike-c-evaluation.md`:

- **Corpus** (user participates — headset recordings, the real mic):
  - N complete conversational turns (EOU must commit at the true end).
  - M turns with deliberate mid-sentence thinking pauses of 2-4 s
    (EOU must NOT commit; the fixed 1.5 s timer FAILS these — the
    headline comparison).
  - Stage-1 windows: mic captures during playback on the headset
    (nobody speaking -> must answer no; user starts speaking -> yes).
  - **Reaction class**: non-interrupting vocal reactions during
    playback ("aah funny", "mm-hm", laughs, asides to oneself) — the
    detector must NOT trigger on these. Real users react to stories
    without wanting to stop them; a false interrupt here kills the
    story the user was enjoying — same severity class as the
    background-speech false trigger.
- **Stage 2 metrics**: premature-cut rate and end-detection delay,
  Jev-EOU vs the fixed timer, over the corpus; polling parameter
  sensitivity (first-candidate delay, poll interval, threshold).
- **Stage 1 metrics**: balanced accuracy of offline "is anyone
  speaking?" on rolling windows (go/no-go bar: >= ~90% [A]); threshold
  and consecutive-window requirements for a stable interrupt trigger;
  **reaction false-trigger rate** on the reaction class, and whether a
  turn-seeking question variant ("Is the speaker trying to interrupt
  and take the turn?") separates reactions from real interrupts better
  than the plain VAD question — Jev's question text is a free
  variable, so the discriminator choice is a measurement, not an
  assumption.
- **Decision recorded in the report**: stage 1 interrupt detector =
  Jev windows (GO) or Silero contingency (NO-GO) — decided before
  stage 1 is built [A].

Evaluation harness is a small script against `jev_client` — not app
code, no loop integration, committed under `tasks/turn-taking/` tooling
or a `scripts/` location the plan decides.

### Piece 2 — Stage 2: Jev EOU endpointing (flag `BELLA_EOU`)

The recorder keeps its VAD boundaries; the COMMIT decision is
delegated:

- `buffered_recorder.py` grows an optional `turn_end_decider` hook:
  an async callable `should_commit(buffer_tail) -> bool` plus a
  candidate policy. In `_process_audio_chunk`, after `voice_detected`,
  silence tracking produces a CANDIDATE at a short fixed delay
  (~0.4 s — below the old timer, since Jev adds its own judgment);
  the async stream loop (`_process_audio_stream`) sees the candidate
  flag, snapshot-trims the buffer tail (~last 8 s [J context limits])
  and awaits the decider. Commit -> today's stop path; not-commit ->
  keep listening, next candidate on the next silence stretch.
- The decider (`src/utility/` or `src/inference/`): wraps
  `jev_client.decide(tail, "Has the speaker finished their current
  conversational turn?")`, P(true) >= threshold (Spike C-tuned,
  ~0.5), with a max-wait ceiling (proposal: 5 s of total silence
  force-commits — never hang on a decision model; trace the
  force-commit). Poll at most every ~0.3-0.5 s per candidate stretch;
  decisions are cheap (28 ms median under load) but the silence clock
  keeps running regardless.
- **Fallback discipline**: decider absent (flag OFF), endpoint
  unreachable, or decision timeout -> the fixed BELLA_TURN_SILENCE
  timer exactly as today. Flag OFF is byte-for-byte today's recorder.
- Loop unchanged: `start_session()` still returns when the recorder
  commits; the only difference is WHAT decided. The `chat.first_token`
  zero-point note from the streaming spec applies: the trace records
  which source committed the turn.

### Piece 3 — Stage 1: barge-in (flag `BELLA_BARGE_IN`)

- **Recorder stays live during Bella's turn**: with the flag ON the
  loop no longer hard-stops the recorder at THINKING; it switches the
  recorder to monitor mode: keep capturing into the rolling buffer,
  suppress the normal voice->turn pipeline (no clip commits, no
  should_stop), so the interrupt detector owns the interpretation.
- **Interrupt detector**: a loop-level asyncio task, alive from turn
  start to turn end (generation AND playback — the pre-first-audio
  window included [streaming spec seam 9]). Every poll interval
  (~300-500 ms) it snapshots the recorder's rolling window (~1-2 s)
  and asks Jev a discriminator question via `jev_client` — plain
  VAD ("Is anyone speaking in this audio?") or the turn-seeking
  variant, whichever Spike C measures as the better
  reaction-vs-interrupt separator. Trigger = P(true) >= threshold on
  the required consecutive windows (both Spike C-tuned; proposal:
  2 consecutive above ~0.8), tuned so the reaction class does not
  trigger. Detector model per the Spike C decision (Jev or the
  Silero contingency).
- **Interrupt action** = the documented recipe, all seams already
  built: `turn_epoch += 1` + `tts_engine.stop()` +
  `await cancel_turn_task(turn_task)`; then restore the recorder from
  monitor mode, trim the buffer to the interrupting speech (the
  recorder's existing speech-boundary logic), and feed it through the
  normal pipeline as the next turn's input.
- **Transcript fidelity** (binding principle 2, roadmap): history
  records what was HEARD, not what was generated. The streaming
  consumer's history append evolves for this path: on an interrupted
  turn, the assistant entry is the text of chunks handed to TTS BEFORE
  the interrupt (chunk granularity; cut mid-flow, no
  `[INTERRUPTED]` tags — small models read cut-off dialogue
  natively). The unspoken remainder goes to the tracer, never to the
  model. Flag OFF keeps today's full-raw-text semantics.
- **Deliberate consequence — resumed turns are reconstructions**:
  after an interrupt + digression + "continue", the continuation is
  rebuilt fresh from the cut point, not resumed from a stored plan —
  the unheard remainder does not exist for the model (principle 2),
  so it CANNOT continue what it never said aloud. Same shape as a
  human interrupted mid-argument. Accepted cost: an interrupted
  multi-step point may land weaker when resumed. The alternative
  (feeding the model its unspoken remainder) is rejected — it
  violates the heard-only transcript and lets the model reference
  things the user never heard.
- **Degradation**: endpoint unreachable or decision timeouts during a
  turn -> barge-in silently degrades to OFF for that turn (recorder
  re-paused), trace records the fallback. A missing interrupt model
  never breaks playback.

### Piece 4 — Warmup and trace

- `warm_models` additionally warms Jev when either flag is ON (cold
  decision is 2.4 s; stage 1 needs Jev warm mid-playback).
- Trace additions (mechanics live here, never in the model's context):
  - `eou.query` — p_true, wall_ms, threshold (every decision).
  - `turn.commit` — source: `timer` | `eou` | `eou-force`, silence_ms.
  - `interrupt.detect` — p_true, window_s (every poll during playback).
  - `interrupt.commit` — epoch, detector model.
  - The existing `chat.first_token` / `stream.complete` events
    unchanged; a barge-in turn ends with `stream.complete=false` by
    construction (already implemented).

### Flag matrix

`BELLA_EOU` and `BELLA_BARGE_IN` are independent; both compose with
`BELLA_STREAM_CHAT` (which is default ON). Notable cells:

- EOU OFF + BARGE_IN OFF: today's loop, byte-for-byte.
- EOU ON + BARGE_IN OFF: smarter listening, playback unchanged.
- EOU OFF + BARGE_IN ON: fixed timer while listening, interrupts
  while speaking — the seams are orthogonal.
- STREAM_CHAT OFF + BARGE_IN ON: generation is already complete when
  Bella speaks, so the interrupt is `tts.stop()` alone (streaming
  spec's matrix cell, unchanged).

Tests cover the seams of each flag independently plus the
interactions that share state (epoch, recorder mode).

## Edge cases

- **Jev eviction mid-conversation** (a big model claims the GPU):
  decisions fail -> both features degrade to their fallbacks (timer /
  paused recorder) per the discipline above; trace records it. No
  crash, no hang.
- **Background speech / speaking to someone else**: false barge-in is
  the killer failure [A]; mitigations are Spike C's threshold +
  consecutive-window tuning, plus the corpus including non-addressed
  speech if it occurs naturally.
- **Non-interrupting reactions** ("aah funny", laughs, backchannel
  murmurs during playback): the user reacting to content is not an
  attempt to take the turn. The discriminator question and trigger
  tuning (Spike C, reaction class) exist exactly for this; if neither
  Jev variant nor the trigger heuristics separate reactions from
  interrupts reliably, stage 1 ships with the reaction false-trigger
  rate recorded as a known cost — it cannot be silently discovered
  later.
- **Interrupt before first audio**: nothing to stop, no SPEAKING
  marker was emitted (streaming seam 9 already handles this); the
  detector polls from turn start, so this window is covered.
- **Interrupt during the user's own turn end ambiguity**: an
  interrupt commits a new epoch; the EOU state machine of the new
  turn starts fresh from the restored buffer.
- **Very long user pauses** (user walked away): EOU max-wait ceiling
  force-commits (5 s proposal); the session manager's existing 60 s
  timeout still bounds the whole session.
- **Barge-in word is 'exit'**: the interrupting utterance flows
  through the normal loop logic — exit handling included.
- **Decision slower than the poll interval**: budget 500 ms; a slow
  decision is a no-op for that poll (the poll loop skips ahead), never
  a queue of pending decisions.
- **Recorder buffer growth in monitor mode**: bounded rolling window;
  the plan sets the exact bound (pre-buffer is 2 s today).

## Reversibility

- Both behaviors are config changes, not code changes:
  `BELLA_EOU=0` and `BELLA_BARGE_IN=0` restore today's loop
  byte-for-byte (same containment philosophy as `BELLA_STREAM_CHAT`).
- Defaults OFF on this branch during development; the shipping
  defaults are decided at acceptance with live evidence (streaming
  shipped default ON after the same gate).
- Accessors follow the existing convention in
  `src/inference/config.py`, documented in the module docstring.
- Flag-off paths remain exercised by tests.

## Acceptance criteria

- [ ] Spike C report in `research/` with measured EOU-vs-timer
      numbers on the recorded corpus; stage-1 detector GO/NO-GO
      decision recorded with data.
- [ ] EOU ON, on the thinking-pause corpus: zero premature cuts where
      the fixed timer cuts; on complete-turns corpus: turn-end
      latency no worse than the fixed timer.
- [ ] Trace panel shows `eou.query` + `turn.commit` with source during
      live use; commit source is visible for every turn.
- [ ] Barge-in ON, live: speaking over Bella stops playback within the
      budgeted decision window (<= ~1 s from speech onset, Spike
      C-tuned), no tail audio, no double-speak, next turn transcribes
      the interrupting utterance; natural reactions during playback
      ("aah funny", laughs) do NOT stop playback at the tuned trigger.
- [ ] Interrupted transcript is naturalistic: assistant entry cut
      mid-flow at chunk granularity, no tags, unheard remainder
      absent from the transcript (present in the trace).
- [ ] Both flags OFF: recorder and loop behavior identical to main
      (regression tests, not spot-checks).
- [ ] Degradation: with the Jev endpoint stopped, a full conversation
      works with both flags ON (fallbacks engage, trace records them,
      no hangs).
- [ ] All existing tests pass; new tests cover the jev client wire
      format, the decider fallback policy, recorder monitor mode,
      epoch discipline on interrupt, and transcript fidelity
      (heard-only on interrupt; full text on normal turns).

## Open questions (for the plan; Spike C resolves the numeric ones)

- Exact EOU poll parameters: first-candidate delay, poll interval,
  threshold, max-wait ceiling (proposals above are starting points).
- Stage-1 trigger: threshold, consecutive windows, window length
  (Spike C).
- Stage-1 detector model: Jev vs Silero (Spike C go/no-go, >= ~90%
  balanced accuracy bar).
- Discriminator question: plain VAD vs turn-seeking variant (Spike C
  reaction-class measurement picks).
- Evaluation harness location (feature tooling vs repo `scripts/`).
- Whether the recorder's listening-path webrtcvad stays forever or
  Jev windows eventually subsume it (out of scope here; noted).

## Future considerations (recorded, not v1 scope)

- **Reaction awareness**: the user's non-interrupting reactions ("aah
  funny") ARE heard by Bella — they could be transcribed and woven
  into the transcript at the position they occurred, no tags
  (principle 2 applied in both directions: record what was heard).
  A small model would then know its story landed well. Needs timing
  alignment and a policy for when a reaction earns a transcript slot;
  naturally belongs with stage 3 (backchannels, both directions)
  — a digression inserted between two assistant chunks must not
  confuse attribution.
