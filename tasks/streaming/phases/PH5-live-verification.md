# PH5 — Live verification & acceptance

Part of `tasks/streaming/plan.md` (PH5); the spec's acceptance
criteria. Detailed directives live in the task files under `task/`.

**Scope**: prove the streaming pipeline live — against the real
inference plane, with real audio — and record the evidence. PH5 is
evidence collection, not feature work: if verification surfaces a
defect, the fix lands as a deviation note + a follow-up (NOTES entry
or a reopened task), not as drive-by changes inside PH5 tasks.

**Binding NOTES entries** (PH4 phase-level):
- Run with `--panel`; long answers must show `chat.chunk` + `tts.chunk`
  DURING generation (overlapping timeline).
- Measure first audio: streaming vs `BELLA_STREAM_CHAT=0` on the SAME
  prompts; log the sequential-sum vs measured comparison (R2 §4.4).
- `chat.first_token` zero-point = `turn_committed` at the THINKING
  point (end of user speech), not listening start.
- Re-measure Jev cls latency with chat streaming + TTS live
  concurrently after streaming lands.
- Turn-taking stage-1 recipe (for the roadmap, not this feature):
  `turn_epoch += 1` + `tts_engine.stop()` + `cancel_turn_task`.

**Live-context facts** (verified this session):
- Plane: llama-swap on :8080 (chat via llama.cpp, audio via
  audiocpp_server v0.9.8); Jev at
  `POST :8080/upstream/qwen_audio_jev/v1/tasks/run`.
- Trace: JSONL at `BELLA_TRACE_FILE` (default /tmp/bella_trace.jsonl),
  reset at loop start — one file per Bella run.
- Docs surfaces: `Bella/.env.example` (flag entries) and `Bella/README.md`
  (env-var table).

## Tasks (in order)

- [x] **PH5TSK1 — flag docs + live smoke**: `.env.example` and README
  gain `BELLA_STREAM_CHAT`; `-m live` suite green; the app boots
  against the plane with `--panel` (welcome plays, loop enters
  LISTENING, clean shutdown).
- [x] **PH5TSK2 — live voice verification** (USER IN THE LOOP: Davide
  speaks): long-answer prompt with streaming ON then OFF, trace files
  collected and analyzed (overlap during generation, first-audio
  comparison, sequential-sum vs measured).
- [x] **PH5TSK3 — Jev contention re-measure + acceptance walk**: cls
  probe while streaming chat + TTS run concurrently; walk the spec's
  acceptance checklist with the collected evidence; record the
  acceptance verdict.

## Phase exit criteria (met 2026-12-15)

- The spec's acceptance checklist walked item by item, each item
  marked with the evidence that proves it (trace files, measurements,
  test output) — in the task final briefs and NOTES if deviations.
- First-audio numbers for streaming vs non-streaming recorded.
- Jev cls latency under concurrent streaming load recorded and
  compared to the earlier 60 ms worst case.
- Flag documentation shipped; `.env.example` runnable as-is.
- The full offline suite stays green (`uv run pytest`).
