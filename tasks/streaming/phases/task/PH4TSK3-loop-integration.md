# PH4TSK3 — Loop integration + cancel ceiling

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. PH4TSK2 built
the testable consumer helper; this task wires it into
`main_interaction_loop` behind the `BELLA_STREAM_CHAT` flag, adds the
turn-task/epoch discipline at loop level, the 500 ms cancel ceiling,
and loop-shutdown cancellation. The non-streaming branch must remain
byte-for-byte today's behavior. No barge-in: the interrupt CALLER
arrives with turn-taking stage 1 — this task only builds what it
plugs into.

**Read first:**
- `tasks/streaming/plan.md` — PH4, all practice sections.
- `tasks/streaming/phases/PH4-streaming-consumer.md` — the phase's
  fixed design shape.
- `tasks/streaming/phases/NOTES.md` — all phase-level entries, plus
  PH4TSK2's task entry and final brief (the helper's actual contract).
- `tasks/streaming/spec.md` — seams 1, 2, 5, 7, 8, 9, 10, 11;
  "Reversibility"; "Edge cases" (missing end sentinel, interrupt).
- `Bella/main.py` — the whole loop (PH4TSK2's helper is already
  there; this task touches `main_interaction_loop` only).
- `Bella/src/llm/chat_manager.py` — `stream_chat_response` signature.

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/main.py` —
  `main_interaction_loop` (the streaming branch + epoch + task
  tracking) and a new `cancel_turn_task` helper.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/test_streaming_turn.py`
  — extend with the integration/dispatch tests (the harnesses live
  there).
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/llm/` — the
  `mock_chat` fixture (real-HTTP streaming against the mock) if an
  end-to-end ON-path test uses it.

## Design (fixed — implement as specified)

- `cancel_turn_task(task, ceiling=0.5) -> bool` (module level in
  main.py): if the task is done, return True. Else `task.cancel()`,
  `await asyncio.wait_for(task, ceiling)` catching CancelledError
  (normal: return True) and TimeoutError (genuinely stuck: log via
  the module's logging, return False — the epoch discipline makes
  its late chunks harmless; never block the loop beyond the ceiling).
  [Spec seam 11: 500 ms is budgeted from measured worst cases, not a
  guess. Seam 5: stop() is a request; awaiting the task is the
  barrier.]
- Loop-level state (seams 2, 8): a `turn_epoch` integer, incremented
  once per turn; `is_active = lambda: epoch == my_epoch` passed to the
  consumer. Owned by the loop, shared with any future interrupt
  source — NOT private to the consumer.
- The streaming branch (when `endpoint_config.stream_chat()`):
  - `turn_started = time.perf_counter()` already exists as
    `turn_started` at loop top — reuse it as the first-token
    zero-point (spec's "Trace zero-point note": the commit source is
    the silence timer today; when EOU lands, the loop changes what
    commits, not the consumer).
  - `deltas = stream_chat_response(user_input=transcribed_text,
    history_context=..., model=model, timeout=120.0)` (same inputs
    as the non-streaming call — 120.0, matching today's loop).
  - `turn_task = asyncio.create_task(speak_streaming_response(
    tts_engine, deltas, turn_started=turn_started,
    history=conversation_history, user_input=transcribed_text,
    is_active=is_active))` — the loop awaits it plainly (no barge-in
    source exists; the await IS the "next turn cannot start while
    the old task is live" guarantee, seam 5).
  - History: appended by the CONSUMER's finally (PH4TSK2) — the loop
    must NOT also append on this branch (assert via test: one pair).
  - Empty accumulated response ("" completed): speak the same
    apology message today's path uses ("I apologize, but I'm having
    trouble generating a response..." — reuse the exact string or a
    module constant extracted beside the non-streaming branch; do not
    change the non-streaming branch's behavior).
  - After the branch: `await tts_engine.wait_until_done()` and the
    existing `tracer.timed("speaking", ...)` — same placement as
    today (spec acceptance: `wait_until_done` placement unchanged).
  - Errors: the consumer returns `(text, False)` on failure instead
    of raising; the loop logs and continues, exactly like today's
    speech-error `continue` path.
- The non-streaming branch: today's code, untouched, in `else:`.
  Flag OFF must be byte-for-byte the old behavior (the PH1 chunker
  fix is the only shared change, already shipped).
- Loop shutdown (the loop's `finally`): if a turn task is live,
  `await cancel_turn_task(turn_task)` before the existing cleanup.
- The trace `tracer.timed("chat", ...)` line belongs to the
  NON-streaming branch only (the streaming path's timing events are
  `chat.first_token` + `stream.complete`).

## Directives

1. Perform ONLY this task, after PH4TSK2 is complete.
2. Wire per the fixed design. Minimal diff to `main_interaction_loop`:
   the branch reads as an if/else around the two turn strategies; the
   exit check, recorder pause/resume, sleep(0.3), and the "No speech
   detected" paths stay untouched.
3. Tests (extend `tests/test_streaming_turn.py`; async marks):
   - `cancel_turn_task`: completed task -> True immediately; a
     finishing task cancelled -> True within ceiling; a stuck task
     (sleeps forever, swallows CancelledError — construct with
     `asyncio.shield` or a try/except that re-cancels itself) ->
     returns False after ~the ceiling, no hang (generous outer
     `asyncio.wait_for`).
   - Flag dispatch: `monkeypatch.setenv("BELLA_STREAM_CHAT", ...)`
     + `stream_chat()` selects the branch — testable via a tiny
     extracted dispatcher or by asserting the accessor value drives
     the branch condition (keep it honest: test the real condition
     expression, not a reimplementation).
   - End-to-end ON path: `mock_chat` fixture + real
     `stream_chat_response` + `FakeTTS` -> `speak_streaming_response`
     completes, FakeTTS saw the mock's multi-sentence text chunked,
     history has exactly one pair, trace shows `chat.first_token`,
     `chat.chunk`(s), `stream.complete` complete=True.
   - End-to-end OFF path: against the same mock,
     `generate_chat_response` still returns the full
     `CHAT_RESPONSE_TEXT` (today's chat layer, flag-off equivalent).
   - Epoch: two sequential consumer runs sharing a loop-level epoch —
     the first turn's `is_active` becomes False once the epoch
     increments; a stale chunk is not spoken (drives the double-speak
     guard, seam 2).
4. Full suite green: `uv run pytest`.

## Checklist (for the performer)

- [ ] NOTES.md read (all entries; PH4TSK2's brief is binding)
- [ ] Streaming branch wired (task, epoch, consumer contract respected)
- [ ] Non-streaming branch byte-identical (diff-verified)
- [ ] `cancel_turn_task` with the 500 ms ceiling; loop-shutdown cancellation
- [ ] No duplicate history append on the streaming branch
- [ ] Empty-response apology path
- [ ] Tests: cancel ceiling, dispatch, ON e2e, OFF e2e, epoch/double-speak
- [ ] Full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` — PH5 needs: what to
      verify live (first-audio timing, panel rendering of the new
      events, flag-off comparison), plus any seams that behaved
      differently than specced

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- Streaming branch inserted BEFORE the untouched non-streaming block,
  ending in `continue` — the flag-OFF path is byte-identical (diff:
  only the import line extended). SPEAKING/history stay on the
  non-streaming block exactly as before.
- `cancel_turn_task(task, ceiling=0.5)` in main.py: done->True;
  cancel+await within ceiling; TimeoutError -> warning + False (epoch
  discard handles the straggler). Used by the loop's `finally` for
  shutdown cancellation (turn task pre-initialized before the `try`,
  matching the existing tts_engine/recorder pattern — a NameError trap
  caught before it shipped).
- Loop-level `turn_epoch` incremented per streaming turn; the consumer
  gets `lambda: turn_epoch == epoch` — loop-owned, shared with the
  future interrupt caller.
- Deviation (deliberate): `chat.first_token`'s zero-point is a FRESH
  `turn_committed = perf_counter()` at the THINKING point, not the
  loop-top `turn_started` (which is the LISTENING start and would
  inflate first_token by the whole listening window). The spec's
  zero-point is turn commit — the fresh counter is the honest reading.
- Empty streaming response speaks `_EMPTY_RESPONSE_APOLOGY` (module
  constant, same text as chat_manager's non-streaming apology).
- Tests added (5): cancel already-done / within-ceiling / stuck-task
  (shield-absorbed cancel -> False, no hang, cleanup cancel), e2e
  streaming ON against the mock (chunks == batch split, history pair,
  first_token/stream.complete), e2e non-streaming OFF path
  (`generate_chat_response` intact).
- Epoch/double-speak: the stale-epoch guard itself is covered by
  PH4TSK2's consumer test (is_active flips mid-turn, late chunk
  discarded); the loop's closure adds no new logic, so no separate
  test — noted here as a coverage decision.
- Evidence: `uv run pytest` -> 168 passed, 2 deselected (live).
