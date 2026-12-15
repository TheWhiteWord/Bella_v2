# PH4 — Streaming consumer + turn-taking seams

Part of `tasks/streaming/plan.md` (PH4); spec design piece 4 + seams
1-11. Detailed directives live in the task files under `task/`.

**Scope**: wire the streaming chat layer (PH2) and the incremental
chunker (PH3) into the interaction loop in `main.py`, behind the
`BELLA_STREAM_CHAT` flag (default ON), with the cancellation seams a
future barge-in will need — but NO barge-in behavior, no VAD during
playback, no endpointing change, no echo gating (spec non-goals).

**Binding NOTES entries (folded into the tasks):**
- PH2: the consumer consumes `stream_chat_response` output — clean
  deltas that RAISE on failure; task cancellation closes the HTTP
  stream (the generator's `finally` does it — the consumer only
  cancels its task). Whole-stream timeout semantics unchanged.
- PH3: one chunker instance PER TURN; `flush()` returns a LIST (cap
  cuts); on cancellation the instance is simply dropped — pending is
  discarded by construction (seam 3 for free). No chunking outside the
  chunker.
- Live-code trap (verified): `RemoteTTS.generate_speech` RESETS
  `is_stopped = False` at its start — the cooperative check must read
  the flag BEFORE handing over each chunk, never after.

**Design shape** (fixed across the tasks):
- The consumer is a helper in `main.py`, `speak_streaming_response(...)`,
  taking an async iterable of deltas — pure orchestration over
  injectable inputs, so its mechanics (chunking, cleaning, cancel,
  discard, history-in-finally) are unit-testable without audio or HTTP.
- The loop owns the epoch: an integer incremented per turn; the
  consumer receives an `is_active()` closure (seams 2/8) and checks it
  between chunks together with `tts_engine.is_stopped`.
- `state=SPEAKING` is emitted LAZILY by the consumer on the first chunk
  handed to TTS — a turn cancelled before first audio never marks
  SPEAKING (seam 9).
- History: the consumer appends user + accumulated raw text ONCE, in
  its `finally` (seam 4). v1 history stays raw; the partial marker is
  the `stream.complete` trace event, not history content.
- Trace: `chat.first_token` (timed from the passed-in turn-commit
  zero-point), `chat.chunk` (index + preview), `stream.complete`
  (true/false), emitted from the consumer.
- Flag matrix: `BELLA_STREAM_CHAT` ON/OFF x barge-in ABSENT (the
  `BELLA_BARGE_IN` flag does not exist yet — ON/ON arrives with
  turn-taking stage 1). Tests cover the ON path (consumer helper),
  the OFF path (today's loop code, untouched), and the cancel seam.

## Tasks (in order)

- [x] **PH4TSK1 — `stream_chat()` config accessor**: the
  `BELLA_STREAM_CHAT` flag beside `chat_effort()`, default ON, with
  its env matrix tests.
- [x] **PH4TSK2 — streaming turn consumer**: `speak_streaming_response`
  in `main.py` + trace events + the full consumer test battery
  (assembly, cleaning, empty stream, mid-stream error, is_stopped,
  cancellation, history-in-finally).
- [x] **PH4TSK3 — loop integration + cancel ceiling**: wire the
  consumer into `main_interaction_loop` behind the flag (turn task,
  epoch, lazy SPEAKING, history via the consumer), the
  `cancel_turn_task` helper (500 ms ceiling), loop-shutdown
  cancellation, dispatch/matrix tests.

## Phase exit criteria (met 2026-12-16)

- Flag ON: a streaming turn speaks chunk-by-chunk with the trace
  showing `chat.chunk`/`tts.chunk` during generation; history gets
  exactly one user+assistant append per turn, in `finally`.
- Flag OFF: today's loop behavior, byte-for-byte (the non-streaming
  branch untouched).
- Cancellation: a cancelled turn task ends within the ceiling, no
  hang, pending discarded (never flushed), no double-speak (epoch
  checks), history still appended once.
- The full suite is green (`uv run pytest`).
- No interaction-semantics change: recorder pause/resume behavior and
  `wait_until_done` placement unchanged (seam 7 respected — the
  consumer never reads recorder state).
