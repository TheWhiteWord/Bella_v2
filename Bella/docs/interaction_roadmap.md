# Bella interaction roadmap — things to look into (2026-12-15)

Prioritized directions for making Bella feel more interactive and lifelike,
recorded for future work. Baseline context: the realtime loop currently runs
STT (~0.1 s) -> chat (~0.15 s) -> streaming TTS (TTFT ~0.1 s), ~0.4 s from end
of speech to first audio, with the trio co-resident on the inference plane.

## Priority 1: LLM -> TTS streaming (start here)

Wait for the full chat response is the last avoidable latency in the pipeline
for long answers. Stream chat tokens, split on sentence boundaries, feed each
completed phrase to `generate_speech` as it arrives.

- Self-contained: `chat_manager` (streaming variant) + `main.py`; the
  sentence chunker in `remote_tts` already exists.
- No interaction-semantics change; fully reversible; visible in the trace
  panel (tts.chunk events appearing during generation).

## Priority 2: Memory (definitely wanted)

Additive, orthogonal to the voice loop.

- Phase 1: rolling summary — Gemma compresses older turns into a compact
  context block injected into the system prompt; replaces the current
  "last 10 turns" cutoff.
- Phase 2: fact extraction during idle moments + recall via the plane's
  `nomic-embed` model, persisted to disk (small local vector store).
- Enables later proactivity: follow-ups, time-aware greetings,
  "you still there?" after silence.

## Priority 3: Turn-taking (flag-guarded, staged, last)

Touches the loop core — hence last, with containment:

- `BELLA_BARGE_IN` env flag, default ON (opt-out: 0/false/off/no): flag off = today's loop,
  byte-for-byte. Reverting is a config change, not a code change.
- Stage 1: keep VAD running during TTS playback (recorder not paused);
  user speech detected while Bella talks -> `tts_engine.stop()` (exists,
  flushes the queue) -> route the interrupting utterance. On the headset,
  speaker echo is not an issue; speakers would need AEC.
- Stage 2: smarter endpointing (the fixed BELLA_TURN_SILENCE=1.5 s is the
  robotic pause): semantic/prosodic end-of-turn detection instead of a
  fixed silence timer.
- Stage 3 (optional): backchannels ("mm-hm", "go on") while the user speaks.
- The trace panel makes every stage debuggable: misbehavior reads as a
  timeline, not a guess.

## Design principles: agent awareness (added 2026-12-15)

How the model knows what is happening — binding for every feature below.
Bella runs a small chat model (Gemma-4-E2B, 8k context, persona ~350
tokens); the budget is persona-first, and mechanical detail must never
compete with conversation for the model's attention.

1. **The agent's world is persona + faithful transcript. Nothing else.**
   The model is never told about streaming, VAD, chunking, TTS, or any
   pipeline mechanics. Her entire reality: who she is (system prompt) +
   what was actually said (transcript). Mechanics live in infra and the
   trace panel.
2. **Transcript fidelity: record what was heard, not what was generated.**
   A response cut short by barge-in ends mid-flow in the transcript and
   the next line is the user's interruption — naturalistic, no
   `[PARTIAL]`/`[INTERRUPTED]` tags, zero instruction tokens; small
   models read cut-off dialogue natively from training data. Content the
   user never heard (cancelled before audio, synthesis failure) is simply
   absent from the transcript — the model cannot be confused by things it
   never said aloud. Unheard content goes to the tracer, never to the
   model.
3. **Proper chat messages, not a blob.** Today's prompt embeds history as
   one text blob ("Given this conversation history: ..."). Restructure to
   a real messages array (system / user / assistant) — small models
   follow structure far better, it is cheaper per turn, and it provides
   the natural slots partial turns and memory need. Belongs to Memory
   Phase 1, which reworks context construction anyway (rolling summary
   replaces the last-10-turns cutoff at the same place).
4. **Token budget is persona-first.** Persona is sacred; transcript window
   and memory block share the rest by explicit accounting. Any awareness
   mechanism that needs a paragraph of instruction gets redesigned, not
   written.
5. **Memory reads as things Bella remembers, not database records.**
   Rolling summary and extracted facts arrive as natural prose inside or
   beside the persona — never JSON, never tagged memory blocks. Hard
   constraint for Priority 2's design.
6. **The self-explanatory test.** Any new awareness mechanism must pass:
   would a human reading the transcript understand what happened without
   a manual? If not, redesign the encoding; do not add instructions.

Immediate implications:
- Streaming v1 is unaffected (no barge-in: everything plays, raw storage
  is faithful). When turn-taking stage 1 lands, history becomes
  heard-only with naturalistic cuts (streaming spec seam 4's evolution
  rule).
- Memory Phase 1 scope: chat-message restructure + summary-as-prose +
  budget accounting, as one workstream.

## Ruled out (recorded with reasons)

- **Presence** (wake word, face/lipsync, denoising): not pursuing for now.
  May revisit denoising if room-noise ASR errors appear.
- **Paralinguistics via qwen3_tts**: the qwen3 clone path is not built for
  it (see docs/qwen3_tts/bella_tts_options.md). Parked consideration:
  a paralinguistic TTS (Chatterbox, or a newer model) as an opt-in plane
  entry later — app-side hook would be `response_cleaner` passing tags
  through instead of stripping them.

## Research findings (2026-12-15, concrete implementable references)

### Streaming (priority 1)

- **KoljaB/RealtimeTTS** (github.com/KoljaB/RealtimeTTS) — Python library
  built for exactly our case: consumes LLM token streams, flushes at
  sentence boundaries, low latency. The reference implementation for the
  sentence-buffer pattern Bella needs; we reimplement the pattern against
  our remote_tts, not the library.
- **"Building Enterprise Realtime Voice Agents from Scratch"**
  (arxiv 2603.05413) — cascade STT->LLM->TTS with streaming; identifies the
  sentence buffer as the critical component. Good architecture cross-check.
- **0xkaz/realtime-voice-agent-demo** (github) — fully local
  (Whisper + Ollama + Piper) with barge-in; useful as a small working
  reference of the whole interaction model.
- **Yogesh2072/streaming-voice-agent** (github) — concurrent streaming
  STT/LLM/TTS; first audio after first sentence.

### Turn-taking (priority 3)

- **Qwen-Audio-Jev-Tiny** (audio.cpp `qwen_audio_jev` family, task `cls`;
  HF: FunAudioLLM/Qwen-Audio-3.1-Jev-Tiny) — the plane-native option and
  the strongest candidate for stage 2. A tiny audio-decision model
  (5-layer audio encoder + Qwen3.5-0.8B backbone + three decision heads)
  that answers questions about audio as probability / label choice /
  rating. Served by the same audiocpp_server as everything else on the
  plane (another opt-in model entry, ~1 GiB class at Q8). Streaming mode:
  mono 16 kHz PCM in, one decision per 160 ms window — real-time.
  - Endpointing (stage 2): ask "Has the speaker finished their current
    conversational turn?" over a rolling window — audio-native EOU
    (prosody + content), unlike LiveKit's transcript-based detector.
  - Barge-in (stage 1): "Is anyone speaking in this audio?" streams at
    97.5-98% VAD accuracy — a candidate replacement for webrtcvad
    during playback, no Silero needed.
  - Bonus capabilities: speaker verification (two-recording comparison —
    "is this Davide?"), language ID, ratings.
  - Measured (audio.cpp, RTX 5090, upstream tutorial set): yes/no 80%,
    streaming VAD 97.5-98%, Q8 matches BF16 on all 100 offline
    decisions — Q8 quantization is safe.
  - Caveats: CC BY-NC-SA 4.0 (non-commercial — fine for Bella); EOU
    accuracy on our real conversations needs evaluation against the
    fixed 1.5 s timer; the server-side HTTP route for task cls is not
    yet verified (doc shows CLI).
- **livekit/turn-detector** (Hugging Face, open weights) — small
  end-of-utterance (EOU) model for semantic endpointing: watches the
  transcript stream and answers "is the user done?". In LiveKit's
  architecture it pairs with Silero VAD: VAD handles interruption
  triggering, the model provides the semantic commit signal — exactly our
  stage 1 / stage 2 split. Runs locally; a mini variant exists as
  fallback. Text-based (reads transcripts) — the Jev model above reads
  audio directly.
- **LiveKit blog series** — "Turn detection for voice agents" (VAD vs
  endpointing vs model-based), "Solving end-of-turn detection v1.0",
  "phrase endpointing" technique. The primer for stage 2 design.
- **Pipecat** (pipecat.ai, open source) — voice agent framework with
  frame-level turn tracking and interruption handling; a patterns mine
  independent of LiveKit.
- **FutureAGI barge-in/turn-taking implementation guide (2026)** —
  engineering-oriented overview of barge-in policies.
- **Silero VAD** — the standard upgrade path over webrtcvad for the
  always-listening stage 1 (better speech/non-speech discrimination,
  still tiny and local).

### Memory (priority 2)

- **mem0** (open source) — the practical local-first memory layer;
  extract/store/recall with an embedder — our plane's nomic-embed slots in.
- **Letta (MemGPT)** — structured core-memory blocks; heavier, but its
  memory-block idea (persona block + user block injected into the system
  prompt) maps cleanly onto Bella's single system prompt.
- **lin-guanguo memory research summary** (llm-memory-research, github
  pages) — reverse-engineered memory patterns from ChatGPT/Claude/Codex
  and the open frameworks; gold mine for choosing a phase-1 design.
- Benchmarks to evaluate against: LoCoMo, LongMemEval.

### Frontier note: full-duplex S2S (revisited)

- **Moshi** (kyutai-labs/moshi, arxiv 2410.00037) — the reference
  full-duplex model; the Inner Monologue paper section is directly
  relevant even for our cascade (parallel text/speech streams).
- **Haru-4B** (per the 2026 S2S comparison at vdf.ai) — Apache 2.0,
  full-duplex, ~12 GB, one consumer GPU — the first S2S that would
  physically fit our card as a standalone experiment, though it would
  own the GPU while running (replaces the trio, not joins it).
