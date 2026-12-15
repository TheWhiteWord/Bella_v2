# PH1TSK2 — `jev_client` transport + tests

Project: Bella, a realtime voice assistant against a local inference
plane. Feature: turn-taking (Jev EOU + barge-in); this task is spec
piece 0's transport. Plan: `tasks/turn-taking/plan.md` (PH1); phase
file: `tasks/turn-taking/phases/PH1-jev-decision-client.md`.

One task at a time. Before starting, read `phases/NOTES.md` — entries
against this task plus phase-level entries. After finishing, append a
final brief here and file discoveries to NOTES.md.

## What to build

`Bella/src/inference/jev_client.py` — the decision transport both
stages and the Spike C harness share. Transport only: encode, POST,
parse, raise. No policy (thresholds, fallbacks, questions live with
callers).

Files:

- `Bella/src/inference/remote_tts.py` — the module-convention
  template: module docstring explaining the WHY, constants at top,
  type-hinted async, per-call HTTP client discipline, transport
  override seam for tests.
- `Bella/src/inference/remote_stt.py` — second convention reference.
- `Bella/tests/inference/mock_endpoint.py` — the `/v1/tasks/run`
  route from PH1TSK1.
- New test file: `Bella/tests/inference/test_jev_client.py`.

Wire reference: survey §1.1-1.5 (request envelope, response schema,
options-as-strings, unknown-option 400, context limits). Route via
the plane: `POST {BELLA_INFERENCE_URL}/upstream/qwen_audio_jev/v1/tasks/run`
— llama-swap does not proxy `/v1/tasks/run`; the upstream path is
required, and the top-level `"model": "qwen_audio_jev"` key is
mandatory (audiocpp_server rejects its absence).

## Directives

1. API: `async def decide(audio, question, decision_type="noul",
   timeout=0.5) -> JevDecision` where `JevDecision` is a small
   dataclass (`p_true: float`, `wall_ms: float`). `audio` accepts
   int16 mono 16 kHz as `np.ndarray` or raw `bytes`; encode WAV
   (stdlib `wave` + `struct`/`tobytes`), base64 WITHOUT a data: URI
   prefix (the server does not strip prefixes).
2. Transport override seam for tests (the `RemoteTTS` pattern): the
   HTTP call goes through a patchable point; offline tests never hit
   the network.
3. Per-call HTTP client, closed per request (`httpx.AsyncClient` in a
   context manager) — same discipline as `generate_stream`; decisions
   are occasional, never hot.
4. Errors raise (httpx errors, non-200, missing/malformed response
   fields). No fallbacks here — callers own fallback policy. A
   response whose `custom_schema_output.schema` is not
   `qwen_audio_jev.decision.v1` raises too.
5. `p_true` from `answers.q1.noul`; `wall_ms` from `timing.wall_ms`
   when present (the mock and the server both provide it; tolerate
   absence with a measured fallback? NO — raise; missing timing is a
   wire change we must notice).
6. Tests, offline against the mock (PH1TSK1): happy path (parse
   p_true/wall_ms), np-array and bytes inputs, request body pinned via
   the recorder (model key top-level, audio_base64 raw, options
   values strings, decision_type), error paths (unreachable endpoint,
   400 unknown option, malformed response, timeout), and the
   per-call-client discipline (two decisions leave no open clients).
7. pyproject pythonpath already includes `Bella/tests/inference` —
   no config changes expected.

## Checklist

- [x] `decide()` produces parsed decisions from the mock; wire pinned.
- [x] Both input types accepted; WAV/base64 encoding correct.
- [x] All error paths raise with clear messages.
- [x] No long-lived clients; transport seam patchable.
- [x] Full suite green (`uv run pytest`).
- [x] Final brief appended; discoveries filed to NOTES.md.

## Final brief (2026-12-16)

**Done**: `Bella/src/inference/jev_client.py` — `decide(audio, question,
decision_type="noul", timeout=0.5) -> JevDecision(p_true, wall_ms)`;
strict int16-mono-16k input validation (ndarray or raw PCM bytes);
plain-base64 WAV encoding (no data: URI, per survey §1.5); strict
parse of `custom_schema_output.data.answers.q1.noul` (per the PH1TSK1
NOTES entry — the `data` level) plus schema check, range check, and
wall_ms requirement; errors raise (`JevClientError` for bad
audio/question/response, httpx errors propagate for transport
failures); `_post` is the patchable transport seam; fresh
`httpx.AsyncClient` per request.

**Boundary shift (recorded)**: the URL resolution landed here instead
of PH1TSK3 — the client cannot be tested without it.
`config.jev_tasks_url()` added: `BELLA_JEV_BASE_URL` override (mock
points here), default derives the plane route from BELLA_BASE_URL.
`BELLA_JEV_BASE_URL` documented in the config docstring. PH1TSK3
adds only the flag accessors.

**Files touched**: new `Bella/src/inference/jev_client.py`;
`Bella/src/inference/config.py` (+`jev_tasks_url`, docstring line);
`Bella/tests/inference/mock_endpoint.py` (+`JEV_TASK_DELAY_S` handler
delay knob, needed for the timeout test); new
`Bella/tests/inference/test_jev_client.py` (18 tests).

**Test evidence**: 18 new tests green; full suite 217 passed, 2
deselected (live) — `uv run pytest`, 2026-12-16.

**Deviations**: none beyond the boundary shift above. The mock's
`Connection: close` discipline was not needed for the tasks route
(httpx clients close per request; the handler uses Content-Length
keep-alive cleanly).
