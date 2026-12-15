# PH2 — Streaming chat layer

Part of `tasks/streaming/plan.md` (PH2); spec design pieces 1-2. This
file lists the phase's tasks in general — detailed directives live in
the task files under `task/`.

**Scope**: an async generator of clean text deltas from the chat
endpoint — `generate_stream` in `llama_client` (transport) and
`stream_chat_response` in `chat_manager` (prompting). No consumer, no
chunker, no flag, no `main.py` changes: those are PH3/PH4.

**Key invariants** (from the spec and NOTES):
- `generate()` and `generate_chat_response()` stay byte-identical.
- Reasoning tokens never leave `generate_stream`: the think-strip is
  incremental and sits inside the transport layer, so a tag split
  across deltas can never leak text into a yielded chunk.
- Error semantics differ from the non-streaming siblings DELIBERATELY:
  the streaming path raises (never yields error strings — they would
  be spoken), letting the future consumer speak-what-arrived and mark
  the turn incomplete (spec edge cases).
- The HTTP stream closes on cancellation (try/finally `stream.close()`),
  so PH4's task-cancel seam has something real to cancel.

## Tasks (in order)

- [x] **PH2TSK1 — mock chat completions route**: POST
  `/v1/chat/completions` on the existing mock endpoint (non-streaming
  JSON + streaming SSE deltas), response text configurable per test.
- [x] **PH2TSK2 — `generate_stream` + incremental think-strip**: async
  generator in `llama_client` mirroring `generate`'s request
  construction with `stream=True`; deltas pass through a stateful
  think-tag filter before being yielded.
- [x] **PH2TSK3 — `stream_chat_response`**: thin wrapper in
  `chat_manager` adding the existing prompt construction; raises
  through, does not convert errors to strings.

## Phase exit criteria (met 2026-12-16)

- `generate_stream(...)` yields the visible content of a streaming
  response as clean deltas; thinking content never appears in any
  yielded delta, no matter how tags straddle delta boundaries.
- `stream_chat_response(...)` yields the same stream with the standard
  prompt construction (verified against the mock's received request).
- `generate()` and `generate_chat_response()` are byte-identical to
  before (diff shows no change to them; their tests pass unchanged).
- The full suite is green (`uv run pytest`).
