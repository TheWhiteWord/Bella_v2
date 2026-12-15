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

### Stage 1 (barge-in) — Jev-Tiny VAD IF the verification program passes; Silero is the contingency, not the plan

User direction (2026-12-15): prefer ONE model for everything; avoid building
a Silero stage 1 only to replace it later. Therefore: do NOT build stage 1
until the Jev verification below resolves. If it passes, stage 1 = Jev;
if it fails on transport or accuracy, stage 1 falls back to Silero — decided
BEFORE building, so nothing gets built twice.

### Stage 2 (endpointing) — Jev-Tiny EOU (decided 2026-12-15)

- Primary: Jev-Tiny EOU ("has the speaker finished their turn?"), rolling
  window, replacing the fixed timer. Audio-native (prosody + content),
  plane-native (one more opt-in entry).
- HTTP feasibility CONFIRMED at source level (2026-12-15): our local
  audiocpp_server binary exposes generic task routes — POST /v1/tasks/run,
  /v1/tasks/stream, /v1/tasks/batch — used by the bundled WebUI for every
  task family. Offline cls over HTTP exists; stage 2's usage pattern
  (one decision per candidate turn-end, GPU idle while the user speaks)
  fits it.
- Required de-risking:
  1. DONE (source level): route table extracted from the server binary.
  2. Spike A (researcher, running): upstream survey of the tasks/run +
     tasks/stream request schemas, SSE artifact formats, and whether any
     chunked-audio-upload mechanism exists for cls -> research/
     jev-http-route-survey.md
  3. Spike B (needs plane up + Jev weights): live probe — one cls request
     over HTTP; latency at rest vs under concurrent TTS load.
  4. Spike C (needs weights + real recordings): EOU accuracy on our real
     conversations vs the fixed 1.5 s timer (CLI is sufficient, no server
     needed); rolling-window VAD accuracy for the stage-1 usage.
- Fallback if Jev EOU disappoints: livekit turn-detector (text-based EOU)
  — cut from primary because it adds a second model with its own runtime.
- Cheap independent improvement (can ship any time): adaptive silence
  threshold (shorter after prosodically-final phrases) — no model needed.

### The stage-1 blocker (found 2026-12-15)

The server's live audio-upload routes exist ONLY for speech and
transcriptions (/v1/audio/speech/live, /v1/audio/transcriptions/live);
there is NO /v1/tasks/live. So Jev's 160 ms streaming mode has no obvious
HTTP transport. Two candidate paths, both pending verification:
- (i) rolling OFFLINE cls decisions (e.g. 1-2 s window every 300-500 ms)
  over /v1/tasks/run — works with today's server, but accuracy of offline
  windows (measured 80% on tutorial yes/no vs 97.5-98% streaming) is
  unverified for VAD use, and it adds request load during playback.
- (ii) upstream /v1/tasks/live support — cleanest, but server-side work.
Spike A reports on (ii)'s feasibility; Spike C measures (i)'s accuracy
with the CLI before any server involvement.

### Spike A results (research survey, 2026-12-15 — research/jev-http-route-survey.md)

Upstream main @ d6ee955c (2026-12-15), verified against tagged releases:

- **Minimum server for Jev: v0.9.8** (PR #1530, merged 2026-12-03; the spec
  file is absent in v0.9.7). Latest stable tag: v0.9.8 (2026-12-08); the
  -mr3-acemusic tag is a themed feature release. Upstream publishes NO
  binaries — source build only.
- **Stage 2 GO (route confirmed)**: POST /v1/tasks/run with
  `request.audio_base64` (raw base64 WAV — NOT a data: URI; the decoder
  does not strip prefixes) + `request.text` (the question) +
  `options.decision_type: noul`. Response carries
  `custom_schema_output.schema = qwen_audio_jev.decision.v1` with
  `answers[q1].noul = P(true)` and `timing.wall_ms`. Exactly the stage-2
  pattern: one decision per candidate turn-end.
- **Stage 1 over streaming mode: NOT reachable via HTTP.**
  `/v1/tasks/stream` is response-streaming only — the full WAV is uploaded
  up front (audio_base64 is IGNORED there); audio must be a server-local
  path. There is no /v1/tasks/live route and none planned (checked OpenAPI
  list, dispatcher, issues). The live routes are ASR/speech-shaped and
  fail for cls models. So Jev's 160 ms streaming mode is usable only via
  the in-process C++ API — not from a Python HTTP client.
- **Stage 1 remaining path: rolling offline windows** over
  /v1/tasks/run (base64 1-2 s WAV every 300-500 ms). Wire cost ~32-64 KB
  per request. Accuracy of OFFLINE windows is the open question
  (upstream measured 80% offline yes/no vs 97.5-98% streaming VAD) —
  Spike C measures it on real audio once the new server runs.
- Traps documented: options values arrive as strings (booleans as
  "true"); unknown options are 400 with a pointer to
  model_specs/qwen_audio_jev.json; context_size 2048 default (max 8192)
  bounds question+audio tokens; offline audio beyond 60 s uses windowed
  encoding and must still fit the context.
- Our downloaded Q8 GGUF is self-describing (embeds the model spec), so
  a v0.9.8 server can load it via --model/--family/--task flags with no
  sidecar files.

### Update decision (2026-12-15)

User decision: update audio.cpp to latest stable (v0.9.8), official
source build. Build underway from the v0.9.8 tag
(ENGINE_ENABLE_CUDA, CUDA_GRAPHS, AUDIOCPP_DEPLOYMENT_BUILD,
arch 89 = RTX 4070 Ti SUPER, 16 cores). Verification sequence before the
plane's binary is touched: spare-port Jev instance -> cls wire-format
probe -> latency at rest -> latency under TTS load -> rolling-window
accuracy on real audio -> trio regression check (STT/TTS entries with
the new binary on spare ports) -> swap into
/mnt/AI/AI_Runtimes/audio.cpp/audiocpp_server -> Bella warmup sanity.

### Verification results (2026-12-15, live-probed after v0.9.8 build)

All measurements on this machine (RTX 4070 Ti SUPER, Jev Q8, CUDA):

| Check | Result | Criterion | Verdict |
|---|---|---|---|
| Jev loads via `--family qwen_audio_jev` | model resident, `loaded: true` | family accepted | PASS |
| Wire format `/v1/tasks/run` + `audio_base64` + noul | matches survey exactly (options as strings, `answers.q1.noul`) | schema | PASS |
| VAD discrimination: speech vs silence | P(true) 0.966 vs 0.004 | wide margin | PASS |
| EOU on complete utterance | P(finished) 0.952 | semantically right | PASS |
| cls latency at rest (warm) | ~17-21 ms | < 500 ms | PASS |
| cls latency DURING TTS synthesis (29 probes) | median 14 ms, p95 20 ms, max 60 ms, zero errors | < 500 ms under load | PASS |
| Trio regression: TTS synthesis (new binary) | valid WAV, Bella voice | behaves | PASS |
| Trio regression: ASR round-trip (new binary) | transcript verbatim | behaves | PASS |
| Plane smoke via llama-swap (new binary, spawned on demand) | TTS OK; STT `/v1/audio/transcriptions` verbatim, RTF 0.196 | plane-level | PASS |

Swap executed: `/mnt/AI/AI_Runtimes/audio.cpp/audiocpp_server` is now
v0.9.8 (423d43f); the 0.9.7 binary is preserved as
`audiocpp_server.bak-0.9.7` (one-`mv` rollback). Staging source tree:
`/mnt/AI/AI_Runtimes/audio.cpp-v0.9.8-src` (keep for rebuilds or delete;
the binary is self-contained).

Go/no-go status: stage 2 (Jev EOU) GO on transport, latency, and every
probed criterion — remaining gate is real-conversation EOU accuracy
(Spike C). Stage 1 (Jev VAD via rolling offline windows): transport and
latency GO; accuracy on real mic audio (incl. playback bleed conditions)
is the remaining gate. TTS-speech probes are extremely promising but are
synthetic audio, not mic captures.

### Plane registration (2026-12-15, complete)

- llama-swap config updated following its conventions: `qwen_audio_jev`
  entry (task cls, offline, Q8 path, measured 1388 MiB -> declared 1400,
  evict_cost 20, kind "cls", capabilities audio+text -> decisions), with
  the routing arithmetic comment extended: realtime quartet
  3100+4500+1350+1400 = 10350 <= 15500 — co-resident all turn.
- Access route (llama-swap does not proxy /v1/tasks/run):
  `POST http://127.0.0.1:8080/upstream/qwen_audio_jev/v1/tasks/run` with
  top-level `{"model": "qwen_audio_jev", "request": {...}}` — the model
  key is required by audiocpp_server. Verified live through the plane:
  cold-start decision 136 ms (incl. spawn+load), warm 33 ms, silence
  control P 0.004.
- Cleanup done: 0.9.7 backup binary and v0.9.8 staging source tree
  deleted (1.3 GB freed); the plane's audio entries all point at the
  canonical /mnt/AI/AI_Runtimes/audio.cpp/audiocpp_server (now v0.9.8)
  — no path fixes were needed.
- llama-swap restarted on the new config (no hot-reload endpoint in
  v279); all models listed, trio smoke re-verified via the plane.

Next step when turn-taking starts: register the Jev entry in llama-swap
config — DONE (see above). Remaining: Bella-side client module + the
real-audio accuracy gates (Spike C).

### Hard blocker record (2026-12-15, pre-update — resolved by the update above)

- The plane (llama-swap :8080, started 2026-12-15 18:28) fronts ALL audio
  services with /mnt/AI/AI_Runtimes/audio.cpp/audiocpp_server — build
  **0.9.7** (git unknown, gcc 13.4.0, cpu+cuda).
- A disposable spike instance on :8199 with
  `--family qwen_audio_jev --task cls` fails at startup:
  "audiocpp_server failed: unsupported model family hint: qwen_audio_jev".
- The downloaded weights (/mnt/AI/Models/GGUF/qwen-audio-3.1-jev-tiny-q8_0.gguf,
  1.26 GB Q8) cannot be served by this build. No llama-swap entry exists
  yet.
- Consequence: the ENTIRE Jev path (stage 1 AND stage 2) is gated on an
  audio.cpp runtime update past 0.9.7. Since the same binary serves the
  STT and TTS of the trio, the update must be regression-checked (Bella
  warmup + a TTS/STT sanity pass) — it touches the whole audio plane.
- Spike commands are prepared and proven to launch; once a Jev-capable
  build replaces the binary, rerun: spare-port server with the model, then
  /v1/tasks/run wire-format probe, latency at rest and under TTS load, and
  the accuracy harness.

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

### Go/no-go criteria (measurable; apply when spikes return data)

Stage 2 (Jev EOU, offline cls per candidate turn-end):
- Accuracy: on recorded real conversations, EOU decisions at least as good
  as the fixed 1.5 s timer (fewer premature turn-cuts AND fewer missed
  ends) — evaluated in Spike C.
- Latency: decision < 500 ms at rest (it ADDS to effective endpointing
  delay: effective turn-end = silence window + decision time).
- Under TTS load (Spike B): decision < 1000 ms — the plane may be idle
  during user speech, but measure the worst case anyway.

Stage 1 (Jev VAD via rolling offline windows, if no live route):
- Accuracy: offline "is anyone speaking?" on rolling 1-2 s windows over
  real mic recordings >= ~90% balanced accuracy — below that, false
  barge-ins make the feature feel broken (the killer failure).
- Latency under concurrent chat+TTS load (the hot path, Spike B):
  decision < 500 ms, i.e. decidable within one query interval
  (300-500 ms polling), or the rolling scheme falls behind real time.
- If either fails: stage 1 contingency is Silero (decided, not built).

## Next steps (when turn-taking work starts)

- Research tasks (researcher): Jev-Tiny HTTP streaming route survey;
  Silero integration patterns for asyncio pipelines; livekit turn-detector
  as documented fallback.
- Spike task (dev): task-cls streaming route against audiocpp_server.
- Evaluation task: fixed-timer vs Jev EOU on recorded conversations.
