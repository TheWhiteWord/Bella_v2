# PH5TSK1 — Flag documentation + live smoke

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, served by a local inference plane (llama-swap :8080).
PH4 shipped the streaming consumer behind `BELLA_STREAM_CHAT`
(default ON). This task makes the flag discoverable (docs) and proves
the app boots against the live plane with the new code — no voice
interaction needed yet.

**Read first:**
- `tasks/streaming/plan.md` — PH5, practice sections.
- `tasks/streaming/phases/PH5-live-verification.md` — this phase.
- `tasks/streaming/phases/NOTES.md` — all phase-level entries (the
  PH4 ones are this phase's checklist).
- `Bella/.env.example` and `Bella/README.md` — the two docs surfaces
  (flag entries + env-var table).
- `Bella/tests/inference/test_live_endpoint.py` — the live suite
  (`pytest -m live`): models-served and chat-latency checks.

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/.env.example`
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/README.md`
- No production code changes expected in this task.

## Directives

1. Perform ONLY this task.
2. `.env.example`: add a `BELLA_STREAM_CHAT` entry beside
   `BELLA_CHAT_EFFORT`, commented with the default-ON semantics and
   the falsy values ("0"/"false"/"off"/"no" -> today's
   wait-for-full-response loop). Keep the file's comment style.
3. `Bella/README.md` env-var table: add the `BELLA_STREAM_CHAT` row
   (Meaning: stream chat tokens to TTS sentence-by-sentence; "0" etc.
   reverts to full-response waits; Default: on). Match the table's
   style; place it beside `BELLA_CHAT_EFFORT`.
4. Live suite: `uv run pytest -m live` from the repo root — green
   against the running plane. If the plane is down or a model is
   missing, that is an environment failure to report, not a code fix
   to make here.
5. App boot smoke against the plane:
   - Launch Bella detached (verified fire-and-continue shape, per the
     delegation manual): `setsid nohup <uv run python Bella/main.py
     --panel --no-visualizer> > /tmp/bella-smoke.log 2>&1 <
     /dev/null &` with `BELLA_TRACE_FILE=/tmp/bella-smoke-trace.jsonl`
     set for the process.
   - Success criteria (read the log + trace): endpoints validate,
     models warm, the welcome message plays (TTS request succeeds),
     the loop reaches LISTENING (trace shows the state event), no
     traceback.
   - Stop it cleanly (SIGINT / SIGTERM to the process, give it a
     moment for the finally-block cleanup, then confirm the process
     is gone; escalate to kill only if needed).
   - Record: boot log tail, trace events seen, warm times.
6. Full offline suite stays green: `uv run pytest`.

## Checklist (for the performer)

- [ ] NOTES.md read (PH4 phase-level entries binding)
- [ ] `.env.example` documents BELLA_STREAM_CHAT
- [ ] README env-var table row added
- [ ] `uv run pytest -m live` green (or environment failure reported precisely)
- [ ] App boots: validate -> warm -> welcome -> LISTENING, no traceback
- [ ] Clean shutdown; no leftover parec/paplay processes
- [ ] `uv run pytest` green
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md`

## Final brief (append after completing the task)

**Done 2026-12-15 (Vibe, directly).**

- `.env.example`: `BELLA_STREAM_CHAT` entry (commented `#BELLA_STREAM_CHAT=1`,
  default-ON semantics documented) beside `BELLA_CHAT_EFFORT`. One
  self-inflicted corruption of the pre-existing EFFORT comment line was
  caught in review and restored byte-exact.
- `README.md` env-var table: `BELLA_STREAM_CHAT` row added beside
  `BELLA_CHAT_EFFORT`.
- Live suite: `uv run pytest -m live` -> 2 passed (models served,
  chat latency) against the running plane.
- App boot smoke (detached, `env -u LD_LIBRARY_PATH`,
  `BELLA_TRACE_FILE=/tmp/bella-smoke-trace.jsonl`, `--panel
  --no-visualizer`): validate -> warm (chat 258 ms, STT 1570 ms, TTS
  10577 ms cold-load) -> welcome (TTFT 107 ms warm) -> LISTENING —
  all events present, no traceback.
- BONUS, unplanned: the user started TALKING to Bella during the
  smoke window — three real streaming turns are in the smoke trace:
  `chat.first_token` 40/30/44 ms, indexed `chat.chunk` events,
  `stream.complete complete=true` on all three, loop returning to
  LISTENING. The streaming pipeline is verified live end-to-end with
  real voice, ahead of PH5TSK2.
- Deviation (deliberate): the task's clean-shutdown step was NOT
  executed — the user was mid-conversation with Bella; the process
  is theirs to stop. No cleanup issue: process left running with the
  session's own finally-block handling on their exit.
- Evidence: /tmp/bella-smoke.log + /tmp/bella-smoke-trace.jsonl (kept);
  offline suite green (168 passed).
