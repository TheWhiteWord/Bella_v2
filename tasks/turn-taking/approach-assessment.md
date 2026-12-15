# Turn-taking approach — pre-research assessment (2026-12-15)

Assessment made BEFORE delegating research, from the roadmap's findings and
Bella's code/constraints, to cut the option space. Decisions recorded here
shape the streaming feature's seams (tasks/streaming/spec.md, "Interaction
with turn-taking") so Priority 1 and Priority 3 compose without rework.

## What we have (verified)

- `Bella/src/utility/buffered_recorder.py`: webrtcvad.Vad(3) decides speech
  vs silence; BELLA_TURN_SILENCE (default 1.5 s) ends the turn on fixed
  silence; recorder fully paused while Bella thinks/speaks (no barge-in).
- `Bella/src/inference/remote_tts.py`: `stop()` exists (terminates pacat,
  drains queue) but nothing calls it mid-turn today.
- Plane: audio.cpp server hosts the STT/chat/TTS trio; Qwen-Audio-Jev-Tiny
  is plane-native (~1 GiB Q8) with VAD (97.5-98%) and EOU decision heads,
  streaming one decision per 160 ms window. Caveats: HTTP route for task
  cls unverified; EOU accuracy on our conversations unmeasured.
- Hardware: one consumer GPU. WITH STREAMING, during playback the GPU runs
  chat generation + TTS synthesis simultaneously — additions to the hot
  path contend with latency-critical work.
- Headset-first: echo is not a stage-1 blocker; AEC paths out of scope.

## Decisions

### Stage 1 (barge-in) — Silero VAD, CPU

- Primary: Silero VAD during playback behind BELLA_BARGE_IN (roadmap's
  flag, default OFF). CPU-only, tiny, well-understood, big upgrade over
  webrtcvad's false-trigger behavior; zero GPU contention with chat+TTS.
- Baseline fallback: un-pausing the recorder with existing webrtcvad —
  ships fastest, acceptable headset-only trial.
- Deferred: Jev-Tiny VAD — revisit after stage 2 proves Jev, for the
  single-model consolidation (one entry serving stages 1+2+speaker
  verification). Reason to defer: per-160ms GPU inference during playback
  and the unverified HTTP route.

### Stage 2 (endpointing) — Jev-Tiny EOU, with a verification spike

- Primary: Jev-Tiny EOU ("has the speaker finished their turn?"), rolling
  window, replacing the fixed timer. Audio-native (prosody + content),
  unlike transcript-based detectors; plane-native (one more opt-in entry).
- Required de-risking (small tasks, before committing):
  1. Spike: verify the audiocpp_server HTTP route for task cls streaming
     (roadmap notes only the CLI is documented).
  2. Evaluation: EOU accuracy on our real conversations vs the fixed 1.5 s
     timer (roadmap explicitly calls for this).
- Fallback if Jev EOU disappoints: livekit turn-detector (text-based EOU)
  — cut from primary because it adds a second model with its own runtime.
- Cheap independent improvement (can ship any time): adaptive silence
  threshold (shorter after prosodically-final phrases) — no model needed.

### Cut (with reasons)

- webrtcvad as the shipping barge-in VAD (false-trigger rate undermines
  the feature; kept as trial baseline only).
- livekit turn-detector as primary (second runtime, text-based, redundant
  with Jev's EOU head).
- AEC / speakers path (headset-first product decision; revisit with
  speakers).
- Full-duplex S2S (Moshi, Haru): replaces the trio, owns the GPU —
  frontier experiment, not this roadmap.

## Consequences for the streaming feature (Priority 1)

1. Seams are approach-agnostic: interrupt source (Silero, Jev, or a button)
   lands on the same seam — cancel the turn task + tts.stop() + close the
   LLM stream + discard (never flush). No rework risk.
2. Streaming consumer must not assume the recorder is paused — stage 1
   un-pauses it during playback. Keep consumer and recorder state
   decoupled.
3. Epoch/turn-id is loop-level state, shared with the future interrupt
   source; not private to the streaming consumer.
4. Stage 2 makes streaming more valuable (earlier turn starts expose
   first-audio latency) — complementary, not conflicting.
5. Stage 3 (backchannels) fits the single TTS queue + epoch discipline;
   no structural obstacle created by streaming.

## Next steps (when turn-taking work starts)

- Research tasks (researcher): Jev-Tiny HTTP streaming route survey;
  Silero integration patterns for asyncio pipelines; livekit turn-detector
  as documented fallback.
- Spike task (dev): task-cls streaming route against audiocpp_server.
- Evaluation task: fixed-timer vs Jev EOU on recorded conversations.
