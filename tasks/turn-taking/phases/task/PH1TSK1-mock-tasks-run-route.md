# PH1TSK1 — Mock `/v1/tasks/run` route

Project: Bella, a realtime voice assistant (STT -> chat -> TTS) against
a local inference plane. Feature: turn-taking (Jev EOU + barge-in);
this task is spec piece 0's test seam. Plan:
`tasks/turn-taking/plan.md` (PH1); phase file:
`tasks/turn-taking/phases/PH1-jev-decision-client.md`.

One task at a time. Before starting, read `phases/NOTES.md` — entries
filed against this task, plus phase-level entries of this phase. After
finishing, append a final brief to this file and file discoveries to
NOTES.md per its conventions.

## What to build

A `/v1/tasks/run` route on the existing test mock, so the Jev client
(PH1TSK2) and every downstream phase test offline. The mock already
serves chat completions for the streaming tests — follow its patterns.

Files:

- `Bella/tests/inference/mock_endpoint.py` — extend. Read it first;
  its chat-completions route (added in the streaming feature) is the
  structural template: module constants for the response payload,
  a request recorder, `Connection: close` on every response (the
  handler loop waits on open connections).
- `Bella/tests/inference/test_remote_tts.py` — for the existing
  mock-test style (fixture patterns, strict asyncio marks).

Wire format (survey, `tasks/turn-taking/research/jev-http-route-survey.md`
§1.1-1.5 — read those sections; the exact field names matter):

- Request: `POST /v1/tasks/run` with top-level `model`, `request`
  (`text`, `audio_base64`), `options` (`decision_type` etc.).
  OPTION VALUES ARRIVE AS STRINGS (§1.5).
- Response: `custom_schema_output` with `schema =
  "qwen_audio_jev.decision.v1"` and `answers.q1.noul` = probability;
  `timing.wall_ms` (§1.3).
- Unknown option -> 400 with a pointer to the model spec (§1.5) —
  implement this trap; it is the behavior downstream code must not
  trip.

## Directives

1. Add module constants (monkeypatch-overridable, the
   `CHAT_RESPONSE_TEXT` pattern): the response probability
   (default e.g. 0.95) and the wall_ms value.
2. Add a request recorder (the `CHAT_REQUESTS` pattern) capturing the
   full parsed body of every `/v1/tasks/run` request, newest last —
   PH1TSK2's tests assert on it.
3. Validate minimally like the real server: missing `model` or
   `request` -> 400; unknown `options` key -> 400. Do not implement
   audio decoding — the mock accepts any `audio_base64` string.
4. Route served on the same mock server instance; no new process or
   port.
5. Tests: route responds with the controllable probability; recorder
   captures bodies; 400 traps behave. Keep them in a sensible existing
   or new test file under `Bella/tests/inference/`.

## Checklist

- [ ] Mock route responds per the survey wire format (§1.1-1.3).
- [ ] Options-as-strings tolerated; unknown option 400s (§1.5).
- [ ] Request recorder + controllable probability constants.
- [ ] Tests green; full suite green (`uv run pytest`).
- [ ] Final brief appended; discoveries filed to NOTES.md.
