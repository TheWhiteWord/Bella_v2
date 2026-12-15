# PH4TSK1 — `stream_chat()` config accessor

## Context

Bella is a realtime voice assistant (Python, asyncio): STT -> chat ->
streaming TTS, all served by a local inference plane. The streaming
consumer (PH4TSK2/3) must be reversible by config alone: `BELLA_STREAM_CHAT`
default ON, flag OFF = today's loop. This task adds the accessor in
the endpoint-config module, following the repo's convention that env
flags live ONLY in `src/inference/config.py` accessors (never
scattered `os.getenv` in the loop).

**Read first:**
- `tasks/streaming/plan.md` — PH4, "Good code practices".
- `tasks/streaming/phases/PH4-streaming-consumer.md` — this phase.
- `tasks/streaming/phases/NOTES.md` — entries against this task, plus
  phase-level entries of this and earlier phases.
- `Bella/src/inference/config.py` — the whole module: `chat_effort()`
  (the accessor pattern to follow), the module docstring's env-var
  list (must gain the new flag).
- `Bella/tests/inference/test_config.py` — the existing accessor tests
  (the pattern for the new matrix tests).

## Files to work with

- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/src/inference/config.py`
  — add `stream_chat()`; extend the docstring's env-var list.
- `/mnt/AI/Projects/Agentic_Workflows/Bella/Bella/tests/inference/test_config.py`
  — add the flag matrix tests.

## Directives

1. Perform ONLY this task. Do not start PH4TSK2.
2. Add `BELLA_STREAM_CHAT` to the module docstring's environment
   variables list (one line, matching the existing style), noting
   default ON and that "0"/"false"/"off" disable streaming (flag OFF
   = the pre-streaming loop, except the PH1 chunker fix which applies
   to both paths).
3. Add `stream_chat() -> bool` beside `chat_effort()`:
   - Default ON: unset/empty -> True.
   - Falsy values -> False: "0", "false", "off", "no"
     (case-insensitive, whitespace-tolerant).
   - Everything else -> True.
   - Google-style docstring explaining WHY (reversibility: reverting
     streaming is a config change, not a code change — same
     containment philosophy as the planned `BELLA_BARGE_IN`).
4. Tests in `test_config.py` following the file's existing fixture
   style (`monkeypatch.setenv` / `delenv`): unset -> True; each falsy
   value -> False; "1", "true", "on", arbitrary text -> True;
   whitespace-padded values behave as their stripped form.
5. Full suite green: `uv run pytest`.

## Checklist (for the performer)

- [ ] NOTES.md read for entries against this task and phase-level entries
- [ ] `stream_chat()` added beside `chat_effort()`, default ON
- [ ] Module docstring env-var list updated
- [ ] Flag matrix tests added (unset, falsy values, truthy values, padding)
- [ ] Full suite green (`uv run pytest`)
- [ ] Final brief appended below
- [ ] Discoveries filed to `phases/NOTES.md` (this task if precise,
      otherwise a phase-level entry naming the future phase concerned)

## Final brief (append after completing the task)

**Done 2026-12-16 (Vibe, directly).**

- `stream_chat() -> bool` in `config.py`, directly after `chat_effort()`
  (verified placement): unset/empty/whitespace -> True; "0", "false",
  "off", "no" (case-insensitive, whitespace-tolerant) -> False;
  everything else -> True.
- `BELLA_STREAM_CHAT` added to the module docstring's env-var list
  (also added the missing `BELLA_CHAT_EFFORT` line to that list — a
  docstring omission found while there; noted as a micro-deviation).
- Tests: default-on (unset/empty/whitespace), falsy matrix (8 values
  incl. padding/case), truthy matrix.
- Evidence: `uv run pytest` -> 154 passed, 2 deselected (live).
