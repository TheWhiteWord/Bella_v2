# PH2TSK2 — `generate_stream` + incremental think-strip

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. Today
`llama_client.generate` waits for the full completion. This task adds
its streaming twin `generate_stream`: same request construction, but
`stream=True`, yielding visible text deltas as an async generator.
Reasoning tokens must never be yielded: thinking models emit
`<think>...</think` blocks, and a tag can straddle any delta boundary,
so the strip must be incremental and stateful. This is transport-layer
work; prompting stays in `chat_manager` (PH2TSK3).

**Read first:**
- `tasks/streaming/plan.md` — PH2, "Good code practices",
  "Comments and hygiene".
- `tasks/streaming/phases/PH2-streaming-chat-layer.md` — this phase
  (error-raises-not-strings contract; stream-close-on-cancel invariant).
- `tasks/streaming/phases/NOTES.md` — entries against this task, plus
  phase-level entries (the PH1 entries are about the chunker; they do
  not bind here but read them).
- `tasks/streaming/spec.md` — design piece 1, "Edge cases" (thinking
  models, missing end sentinel), "Interaction with turn-taking" seam 1.
- `tasks/streaming/research/streaming-cascade-patterns.md` — section
  5.3 (skip empty deltas and `content=None` chunks), 5.4 (stop before
  first audio / cancellation closes the stream).

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/src/llm/llama_client.py`
  — `generate` (request construction to mirror: `_default_model`,
  `_base_url`, system prompt message, temperature/top_p/max_tokens,
  `reasoning_effort` via `extra_body`) and the existing batch
  think-strip `re.sub` in `generate`. New code: `generate_stream` and
  a stateful filter class. `generate` itself: UNTOUCHED.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/inference/mock_endpoint.py`
  — the chat completions route from PH2TSK1 (`CHAT_RESPONSE_TEXT`).
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/inference/test_e2e.py`
  — the `mock_env` fixture pattern for wiring `BELLA_BASE_URL` /
  `BELLA_CHAT_MODEL` at the mock.
- New test file `Bella/tests/llm/test_llama_client_stream.py` (create
  `Bella/tests/llm/` with an `__init__.py`, matching the tests tree) —
  this task's tests; keep pure-filter unit tests separate from
  end-to-end generator tests in the same file.

Environment note: openai SDK 2.24.0 — the async stream object supports
`await stream.close()`; use `try/finally` around iteration so task
cancellation (GeneratorExit / CancelledError) closes the HTTP stream.

## Directives

1. Perform ONLY this task, after PH2TSK1 is complete.
2. `generate_stream` signature: mirror `generate` —
   `prompt, model=None, system_prompt="", verbose=False, timeout=60.0` —
   but return `AsyncGenerator[str, None]`. Same request construction
   (model resolution via `_default_model`, messages list, temperature
   0.7, top_p 0.9, max_tokens None, `reasoning_effort` extra_body when
   configured), with `stream=True`.
3. Iterate the stream with `try/finally: await stream.close()` so the
   HTTP stream closes on normal end, error, or cancellation. Skip empty
   deltas and chunks where `delta.content` is None [R2 5.3]. Apply the
   overall timeout with `asyncio.timeout(timeout)` around iteration
   (Python 3.11).
4. Incremental think-strip — a small stateful class (e.g.
   `ThinkStripFilter`) with `feed(delta: str) -> str` (clean text to
   emit now) and `flush() -> str` (at normal stream end):
   - States: outside / inside a think block; plus buffering of a
     partial tag prefix (a delta ending in `<th`, `<`, etc. must wait
     for the next delta before deciding).
   - Everything between `<think>` and `</think` is swallowed, never
     yielded, no matter how the tags straddle deltas. `</think`
     consumes its closing `>` (tolerate `</think` + `>` split across
     deltas).
   - Outside a think block, a partial-tag buffer that turns out to be
     plain text is emitted (the caller must never lose visible text).
   - `flush()` at stream end: if still inside a think block, discard
     (never speak thinking; the batch regex leaves an unclosed block
     in — for streaming, swallowing is the safe side and history is a
     PH4 concern). A trailing partial-tag buffer at flush is discarded
     (at most a few chars of garbage, never spoken as a chunk).
   - `generate` keeps its batch regex UNCHANGED — do not unify them in
     this task; record the divergence in NOTES for PH4/PH5.
5. Error contract (DELIBERATE deviation from `generate`'s
   error-string returns, per the phase file): `generate_stream` RAISES.
   Connection failure before any delta raises; a mid-stream error
   raises after prior yields have happened; timeout raises
   `TimeoutError`. Never yield or return error strings — they would be
   spoken. Document this in the docstring.
6. Tests (new file per "Files to work with", `@pytest.mark.asyncio`
   everywhere, mock via `mock_env`-style fixtures — do not duplicate
   the fixture, import or re-create locally as appropriate):
   - Filter unit tests, delta-size independent: the same think-tagged
     text fed as 1-char, 3-char and whole-string deltas produces the
     same clean output; tags split at every boundary position; text
     before and after the block preserved exactly.
   - End-to-end against the mock: visible content assembles to
     `CHAT_RESPONSE_TEXT`; small deltas arrive (at least 2 yields for a
     multi-piece response); empty/None content chunks skipped (add a
     monkeypatched knob on the mock if needed).
   - Think-tagged response (set `CHAT_RESPONSE_TEXT` to text with
     `<think>...</think` around visible content): nothing from inside
     the block is ever yielded; visible text after it arrives.
   - Error paths: endpoint unreachable raises; generator closes the
     stream on normal end (mock stays consistent, no hang).
   - `generate()` behavior unchanged: its existing callers' tests pass.
7. Full suite green: `uv run pytest`.

## Checklist (for the performer)

- [ ] NOTES.md read; plan practices read; PH2TSK1's brief read
- [ ] `generate_stream` added (mirrors `generate`'s construction, `stream=True`)
- [ ] Stream closed in `finally`; empty/None deltas skipped; timeout applied
- [ ] `ThinkStripFilter` with `feed`/`flush`, partial-tag buffering, delta-size independence
- [ ] Raises on error/timeout; never yields error strings; docstring documents the contract
- [ ] `generate` untouched (diff-verified)
- [ ] Tests: filter delta-size independence, assembly, think exclusion,
      error paths, no-hang termination
- [ ] Full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` (especially: think-strip
      divergence from the batch regex as a phase-level entry for PH4/PH5)

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- `generate_stream` in `llama_client.py`: mirrors `generate`'s request
  construction with `stream=True`; skips empty choices and
  `content=None` deltas; `asyncio.timeout(timeout)` around iteration;
  `finally` closes both the SDK stream and the per-call client.
- `ThinkStripFilter` (`feed`/`flush`) + `_partial_tag_suffix_len`:
  states outside/inside plus partial-tag buffering and an expect-`>`
  state (a `</think` + `>` split across deltas would otherwise leak a
  visible `>` — caught by the every-boundary split test).
- Error contract as directed: raises (never yields error strings),
  documented in the docstring.
- Tests `Bella/tests/llm/test_llama_client_stream.py` (new dir +
  `__init__.py`): filter whole-string/1-char/every-boundary splits,
  close-tag split, text around block, passthrough, unclosed block,
  partial-tag hold/release, flush discard; stream assembly (>=2
  deltas), thinking exclusion, unreachable-endpoint raise,
  cancel-terminates-without-hang.
- `pyproject.toml`: pythonpath now also `Bella/tests/inference` so the
  new tests/llm dir can import `mock_endpoint` (deviation from "no
  config changes" — one additive line; noted here).
- Mock route adjustment (same commit): both chat branches send
  `Connection: close` — with the OpenAI client's keep-alive, the
  single-threaded mock's handler loop never returned to its shutdown
  check and `MockEndpoint.stop()` hung the whole suite at teardown
  (found via PYTHONFAULTHANDLER stack dump). Production fix in the
  same discovery: `generate_stream` now awaits `client.close()` in
  its `finally` — the per-call client's pool otherwise outlives the
  stream.
- Evidence: `uv run pytest` -> 67 passed, 2 deselected (live), 6.7 s,
  no hang; `generate()` diff-verified untouched (only the typing
  import line extended).
- For PH2TSK3: import `generate_stream` and `ThinkStripFilter` from
  `src.llm.llama_client`; the generator raises, so the wrapper must
  not catch. For PH4: `client.close()` in the finally covers the
  cancel path; the consumer only needs to cancel its task.
