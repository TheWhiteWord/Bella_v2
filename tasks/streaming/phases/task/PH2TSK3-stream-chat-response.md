# PH2TSK3 — `stream_chat_response` in chat_manager

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. `chat_manager`
owns prompting: `generate_chat_response` builds the history+system
prompt around `llama_client.generate`. This task adds its streaming
twin so `main.py` (PH4) can consume an async generator of deltas with
the SAME prompt construction. It is a thin wrapper: no error
conversion, no accumulation, no cleanup — the consumer owns those.

**Read first:**
- `tasks/streaming/plan.md` — PH2, "Good code practices",
  "Comments and hygiene".
- `tasks/streaming/phases/PH2-streaming-chat-layer.md` — this phase.
- `tasks/streaming/phases/NOTES.md` — entries against this task, plus
  phase-level entries; read PH2TSK2's task-level entry and brief (the
  generator's contract this wrapper passes through).
- `Bella/src/llm/chat_manager.py` — current, full file.

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/src/llm/chat_manager.py`
  — add `stream_chat_response`; `generate_chat_response` UNTOUCHED.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/src/llm/llama_client.py`
  — `generate_stream` from PH2TSK2 (import it; do not modify).
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/llm/test_llama_client_stream.py`
  — PH2TSK2's test file (fixtures/mock wiring live there); extend it
  or add a sibling `test_chat_manager_stream.py` in the same folder.

## Directives

1. Perform ONLY this task, after PH2TSK2 is complete.
2. `stream_chat_response(user_input, history_context, model=None,
   timeout=20.0)` -> `AsyncGenerator[str, None]`: resolve the model
   (`endpoint_config.chat_model()` fallback like the sibling), build
   the system prompt via `PromptConfig().get_system_prompt()`, and
   delegate to `generate_stream` with the SAME prompt text as the
   sibling: `f"Given this conversation history:\n{history_context}\n\n
   Respond to: {user_input}"`. Byte-identical prompt construction.
3. Pass errors through — do NOT catch and convert to friendly strings
   like the sibling does: the streaming consumer must distinguish
   clean-end from failed-stream (spec edge cases). No `print` calls
   in the new code (the sibling's debug prints stay as they are — do
   not touch them in this task; hygiene applies to new code).
4. Tests (extend the PH2 test folder):
   - Prompt construction: the mock receives the expected messages
     (system prompt present, user content exactly the history+input
     format above) — assert against the request the mock saw.
   - Delta pass-through: the concatenated yields equal the mock's
     `CHAT_RESPONSE_TEXT`.
   - Think-tagged content: only visible text is yielded.
   - Model resolution: default model used when `model=None`
     (`BELLA_CHAT_MODEL` env), explicit model passed through.
   - Error passthrough: with the endpoint down, calling the generator
     raises (not a friendly string).
5. `generate_chat_response` byte-identical (diff-verified); its
   existing behavior/tests unchanged.
6. Full suite green: `uv run pytest`.

## Checklist (for the performer)

- [ ] NOTES.md read (incl. PH2TSK2's entry/brief); plan practices read
- [ ] `stream_chat_response` added (same prompt construction, delegates to `generate_stream`)
- [ ] Errors pass through unconverted; no `print` in new code
- [ ] Tests: prompt construction, delta pass-through, think exclusion,
      model resolution, error passthrough
- [ ] `generate_chat_response` untouched (diff-verified)
- [ ] Full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` (task-level if precise,
      otherwise a phase-level entry naming the future phase concerned)

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- `stream_chat_response` in `chat_manager.py`: byte-identical prompt
  construction to the sibling (`Given this conversation history:\n...
  \n\nRespond to: ...` + `PromptConfig` system prompt), delegating to
  `generate_stream`; errors pass through unconverted; no prints.
- `generate_chat_response` untouched (diff: only the import line
  extended to `generate, generate_stream`).
- Mock addition: `CHAT_REQUESTS` (module-level list, newest last)
  records every `/v1/chat/completions` body — this is how the tests
  assert prompt construction and model resolution.
- `mock_chat` fixture moved to `Bella/tests/llm/conftest.py` (shared
  by both stream test files, no duplication).
- Tests `test_chat_manager_stream.py` (6): prompt construction
  (system message present, exact user-content format), default +
  explicit model resolution, delta pass-through (>= 2 deltas),
  think-tagged exclusion, error passthrough (raises).
- Evidence: `uv run pytest` -> 73 passed, 2 deselected (live).
- For PH4: consume `stream_chat_response` directly; it is the single
  entry point the interaction loop needs. Nothing else in the chat
  layer has to change for the consumer.
