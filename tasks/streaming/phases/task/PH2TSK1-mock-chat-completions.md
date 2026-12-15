# PH2TSK1 — Mock endpoint: chat completions route

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. The test suite
mocks the OpenAI-compatible plane with a stdlib HTTP server
(`mock_endpoint.py`) — it currently serves /v1/models, audio/speech
and audio/transcriptions, but NOT /v1/chat/completions. PH2TSK2 needs
a fake chat endpoint that streams SSE deltas so `generate_stream` can
be tested without a live plane. This task adds that route. It is test
infrastructure only: no production code changes.

**Read first:**
- `tasks/streaming/plan.md` — PH2, "Good testing practices",
  "Comments and hygiene".
- `tasks/streaming/phases/PH2-streaming-chat-layer.md` — this phase.
- `tasks/streaming/phases/NOTES.md` — entries for this task, plus any
  phase-level entries.
- `Bella/tests/inference/mock_endpoint.py` — the whole file; match its
  style (stdlib only, module constants, `_json` helper, SSE pattern in
  the audio/speech route).

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/inference/mock_endpoint.py`
  — extend this file; do not create a new one.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/inference/test_e2e.py`
  — the `mock_env` fixture pattern (`monkeypatch.setenv("BELLA_BASE_URL",
  server.base_url)` + `BELLA_CHAT_MODEL=mock-chat`); PH2TSK2's tests
  will reuse it — do not duplicate it here.

## Directives

1. Perform ONLY this task. Do not start PH2TSK2.
2. Add `do_POST` handling for `/v1/chat/completions`:
   - Non-streaming (no `"stream": true` in the body): a standard chat
     completion JSON — `{"id", "object": "chat.completion", "choices":
     [{"index": 0, "message": {"role": "assistant", "content": TEXT},
     "finish_reason": "stop"}]}` — via the existing `_json` helper.
   - Streaming (`"stream": true`): the OpenAI SSE wire format — `data: `
     + JSON chunks `{"id", "object": "chat.completion.chunk",
     "choices": [{"index": 0, "delta": {"content": TOKEN}, ...}]}`,
     tokenized from the configured text, terminated by
     `data: [DONE]`. Follow the existing SSE response pattern in the
     audio/speech route (Content-Type: text/event-stream,
     Content-Length, write payload).
3. The response text is configurable per test: a module-level
   `CHAT_RESPONSE_TEXT = "..."` constant beside `MODELS`/`VOICES`
   (same style), which tests override with `monkeypatch.setattr` on
   the `mock_endpoint` module. Tokenization: split the text into small
   pieces (a few characters each, e.g. chunks of 3-5 chars) so callers
   see realistic delta granularity — never one giant delta.
4. Optional realism knobs ONLY if trivial to add in the same style:
   a module-level list of chunk strings, or a way to emit a
   `content=None` reasoning chunk first. If it complicates the file,
   leave it out — PH2TSK2 can monkeypatch `CHAT_RESPONSE_TEXT`.
5. No production code changes, no new dependencies, no network in
   tests. Full suite green: `uv run pytest` (existing tests unaffected —
   the new route only activates when called).

## Checklist (for the performer)

- [ ] NOTES.md read for entries against this task and phase-level entries
- [ ] POST /v1/chat/completions handled (non-streaming JSON + streaming SSE)
- [ ] `CHAT_RESPONSE_TEXT` module constant, overridable per test
- [ ] SSE chunks follow the OpenAI delta wire format, ending `data: [DONE]`
- [ ] Streamed deltas are small pieces, not one block
- [ ] Existing mock behavior unchanged (audio, voices, models, transcriptions)
- [ ] Full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` (this task if precise,
      otherwise a phase-level entry naming the future phase concerned)

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- `POST /v1/chat/completions` added to the mock: non-streaming
  `chat.completion` JSON via `_json`; streaming `chat.completion.chunk`
  SSE events (4-char pieces, final stop chunk, `data: [DONE]`), same
  Content-Length SSE pattern as the audio route.
- `CHAT_RESPONSE_TEXT` module constant beside `MODELS`/`VOICES`,
  monkeypatch-overridable per test.
- Deviation: skipped the optional realism knobs (directive 4) — None
  content chunks can be monkeypatched in PH2TSK2 tests if needed.
- Evidence: suite green (54 passed, 2 deselected) + a direct wire
  check: streaming reassembles to `CHAT_RESPONSE_TEXT` over 13
  chunks, non-streaming returns the full `chat.completion`.
- For PH2TSK2: the SSE response sets Content-Length and sends the
  whole payload at once (mock realism, not chunked HTTP); tests that
  need incremental arrival should not depend on socket-level timing.
