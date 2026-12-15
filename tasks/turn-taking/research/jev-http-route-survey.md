# Qwen-Audio-Jev Tiny over `audiocpp_server`: HTTP route survey

**Subject:** using `task=cls`, `family=qwen_audio_jev` (Qwen-Audio-3.1-Jev-Tiny) as Bella's
single turn-taking model (VAD + end-of-utterance) through the self-hosted
`audiocpp_server` (audio.cpp).

**Repository:** `0xShug0/audio.cpp` on GitHub (the audio.cpp / `audiocpp_server`
project). The Hugging Face org is `audio-cpp`; model weights for this family are
in the `audio-cpp/Audio-Decision` repo, not in the audio.cpp GitHub repo.

**Revision surveyed:** upstream `main` at commit `d6ee955c95e3d48431008e7d927e214c374552df`
(2026-12-15), i.e. after release v0.9.8 (2026-12-08). [22]

**Method:** upstream source and docs read directly, plus the repository's own
release/PR history. The local server was not started and no request was executed
against a live binary, so every wire example below is **shaped from the
implementation and the generated API contract**, not a captured response. Where
the generated `api.md` and the C++ disagree, the C++ wins and the discrepancy is
called out.

**Scope note:** this is a route/schema survey only. No model quality comparison,
no alternative turn-taking models, no Silero/LiveKit work, per the task limits.

---

## 1. `POST /v1/tasks/run` for `task=cls` / `family=qwen_audio_jev`

### 1.1 Transport and envelope

`POST /v1/tasks/run` with `Content-Type: application/json`. The preferred shape is
`{"model": "<registered id>", "request": { ... }}`. If `request` is absent, the
root object supplies the inputs; when `request` is present, outer input/option
fields are ignored and only `model` and `busy_timeout_ms` remain top-level. [3][5]

`request` is the same object the `audiocpp_cli` request sequence uses: a
`TaskRequest` whose model-specific fields live in an `options` string map. Extra
top-level fields are **not** forwarded automatically; put model-specific settings
in `options`. [3]

Key fields for this family:

| Field | Role for `cls` |
|---|---|
| `request.audio` | Server-local **WAV path** (absolute, or relative to the server's request base: normally its cwd, or the executable directory with native UI management). No automatic resampling is promised. [3] |
| `request.audio_base64` | Base64-encoded **WAV bytes** (or, per the docs, a `data:audio/wav;base64,...` URI). **Only `/v1/tasks/run` reads this field.** Mutually exclusive with `audio`; invalid inline audio returns HTTP 400; the 2 GiB `max_request_body_bytes` limit covers the JSON body including Base64 expansion. [3][5] |
| `request.text` | The question/Instruction. `text_input` takes precedence over the `question` option; if both are present and differ, the model returns an error. Empty text is rejected. [9] |
| `request.options.question` | Alternative to `text` (used by the WebUI question field). Same value as `text` if both are set. [9] |
| `request.options.decision_type` | `choice` (default `noul`), `noul`, or `score`. [2][9] |
| `request.options.criteria` | Choice: ordered JSON array of 2–64 labels, or an object mapping label → description/null (source order defines both prompt and logit order). Score: ordered level array of 2–10. Noul: `[0,1]` or a true/false description object. Defaults for `noul` are true/false descriptions. [2][9] |
| `request.options.question_id` | Identifier retained in the prompt and returned under `answers`; default `q1`. Must be non-blank. [2][9] |
| `request.options.audio_roles` | JSON array of `input`, `reference`, or `comparison`, one per recording, in attachment order (the main audio is `audio_0`; a `voice_ref` is `audio_1`). Defaults all `input`; must be 1–2 entries and must match the recording count. [2][9] |
| `request.options.pad_final_chunk` | Boolean; zero-pad a final partial 160 ms streaming window instead of rejecting it. Streaming-only in effect; declared as a request option so it is accepted on this route. [2][9] |
| `request.options.score_values` | Optional JSON array of strictly increasing numbers, one per Score level; adds `mapped_score` and `score_mapping` without changing the prompt. [2][9] |
| `request.artifacts` | Input artifacts (not needed for a plain `cls` decision); each needs `id`, `kind`, and one of `payload` (Base64) or `path`. [3] |
| `busy_timeout_ms` | Top-level; shortens the model-lock wait, never weakens the server ceiling. [3] |

**Important type detail:** `options` is an object whose values are converted to
option **strings**. JSON strings pass through; numbers/booleans become their
textual form; arrays/objects/null are JSON-serialized into the string. So
`"criteria": ["English","French"]` arrives as the string `["English","French"]`,
which is exactly what the model parses; `"pad_final_chunk": true` arrives as
`"true"`. A request option that is not declared in the model spec is rejected
with HTTP 400 and an error naming the option and pointing at
`model_specs/qwen_audio_jev.json`. [5][9][2]

Declared request options for this family (from the spec): `question`,
`decision_type`, `criteria`, `pad_final_chunk`, `question_id`, `audio_roles`,
`score_values`. Session options are `qwen_audio_jev.weight_type`
(`native`/`f32`/`f16`/`bf16`/`q8_0`, default `native`) and
`qwen_audio_jev.context_size` (2048 default, 256–8192). [2]

### 1.2 Example request (Choice)

```json
{
  "model": "jev-cls",
  "request": {
    "audio_base64": "UklGRi... (Base64 WAV, 16 kHz mono)",
    "text": "What language is being spoken?",
    "options": {
      "decision_type": "choice",
      "criteria": ["English", "French", "German", "Japanese"],
      "question_id": "q1"
    }
  }
}
```

Equivalent with a server-side file instead of inline audio:

```json
{
  "model": "jev-cls",
  "request": {
    "audio": "/var/lib/bella/media/utterance.wav",
    "text": "Has the speaker finished their current conversational turn?",
    "options": {
      "decision_type": "noul",
      "question_id": "q1"
    }
  }
}
```

For a two-recording comparison (e.g. speaker verification), add a second recording
through `voice_ref` and set `audio_roles`:

```json
{
  "model": "jev-cls",
  "request": {
    "audio": "/var/lib/bella/media/utterance.wav",
    "voice_ref": "/var/lib/bella/media/enrollment.wav",
    "text": "Is the speaker in the second recording the same person as the first?",
    "options": {
      "decision_type": "noul",
      "audio_roles": ["input", "reference"],
      "question_id": "q1"
    }
  }
}
```

`audio_roles` must be a JSON string in the HTTP map (an array is serialized for
you), e.g. `"audio_roles": "[\"input\",\"reference\"]"`. [2][9]

### 1.3 Response

`TaskResult`. For `qwen_audio_jev` the model sets **no** `text`, `audio`,
`words`, `segments` or `speaker_turns`; it sets only `custom_schema_output` and
`timing`. So the response body is essentially:

```json
{
  "custom_schema_output": {
    "schema": "qwen_audio_jev.decision.v1",
    "data": {
      "model": "qwen-audio-3.1-jev-tiny",
      "answers": {
        "q1": {
          "type": "choice",
          "choice": "English",
          "probabilities": { "English": 0.71, "French": 0.12, "German": 0.10, "Japanese": 0.07 }
        }
      }
    }
  },
  "timing": { "wall_ms": 26.4 }
}
```

The per-type shape inside `answers[q1]` (from `decision_answer`):

| `decision_type` | Answer object |
|---|---|
| `noul` | `{"type":"noul","noul":<P(true)>}` |
| `choice` | `{"type":"choice","choice":"<label>","probabilities":{"<label>":<p>,...}}` |
| `score` | `{"type":"score","score":<expected 0-based level index>,"legend":{"0":"<level0>",...}}`, plus `mapped_score` and `score_mapping` when `score_values` was supplied |

`timing` is `{"wall_ms": ...}` when the result has no audio output; when there is
one audio output it also carries `audio_duration_ms` and `rtf`. [6]

Because the decision is a custom schema and not OpenAI-style text, a client must
read `custom_schema_output.schema` + `.data.answers[question_id]`; there is no
`text` field to parse.

### 1.4 Which execution path `/v1/tasks/run` takes

The server picks the path from the **model entry's `mode`**, not from the route:

* `mode: "offline"` → the offline session → `qwen_audio_jev.decision.v1` with
  `timing.wall_ms`.
* `mode: "streaming"` → the streaming session → `qwen_audio_jev.streaming.v1`
  with the full step list, but `timing` is still the whole-request
  `{"wall_ms": ...}` (not `ttft_ms`). [5]

The same family can be registered twice (one offline id, one streaming id) — the
repo's own example config does this for another family. [app/server/example.json]

### 1.5 Constraints and gotchas for this route

* Audio must be a decodable **WAV**; the model converts to mono 16 kHz internally.
  There is no promised auto-resample of a non-WAV container. [3][9]
* Offline audio beyond 60 s is encoded in the checkpoint's 6,000-frame windows
  and combined into one question context; the whole thing must still fit
  `context_size` (2048 default, max 8192) or the run errors. [9]
* `pad_final_chunk` does not apply to the offline path; it only matters when the
  entry runs in streaming mode and the final 160 ms window is partial. [9]
* `audio` + `audio_base64` together → 400 `provide only one of audio or
  audio_base64`. [5]
* **Docs-vs-code:** `api.md` says `audio_base64` accepts a
  `data:audio/wav;base64,...` URI. At this revision the handler passes the raw
  string to a Base64 decoder that has no data-URI prefix handling, so a URI
  prefix should produce a 400 "must contain a valid Base64-encoded WAV". Send raw
  Base64; verify the data-URI form before relying on it. [3][5]
* `voice_ref` inline Base64 is supported (path string, `{"type":"path","path"}`,
  or `{"type":"base64","data"}`, ≤5 MiB), but the same data-URI caveat applies
  to the decoder; the documented shapes are path and Base64. [17][3]

---

## 2. `POST /v1/tasks/stream`: what "stream" means, and the wire schemas

### 2.1 It is response streaming only — the audio is fully uploaded up front

`/v1/tasks/stream` takes **the same body as `/v1/tasks/run`**, with one
exception worth knowing: `audio_base64` is **silently ignored**, not rejected.
The run handler is the only place the server decodes Base64 audio
(`app/server/runtime.cpp` `handle_generic_run`); the stream handler builds the
request through the generic CLI JSON parser, which has no `audio_base64` field.
Audio must therefore go in `request.audio` as a server-local WAV path — and a
request with neither is rejected at runtime, because a streaming run needs audio
samples. [3][5][8]

The handler runs the model's **streaming session** over that already-buffered
recording: `start_stream()`, then feeds the entire WAV through
`process_audio_chunk()` in the model's preferred chunk (2560 samples = 160 ms at
16 kHz for this model), then `finish_stream()`. [5][8]

Consequences:

* It is **not** incremental audio upload. There is no way to push 160 ms windows
  as they arrive on this route; the whole recording must exist on the server (or
  be base64'd — but `audio_base64` is ignored here, so in practice a file path).
* It is output streaming: the model emits one event per produced chunk as it
  computes, and the final result is sent at the end.
* The route always uses the streaming implementation. It requires the family to
  provide streaming execution; if it does not, the request fails (JSON path: a
  500 `server_error`; SSE path: an `error` event after headers). [5]

### 2.2 Response modes

* **Default (no top-level `stream_format`, or `null`):** one JSON body after the
  run: `{"events":[ ... ],"result":{ ... }}`, where `events` is the array of
  per-chunk objects and `result` is the final `TaskResult` with `timing.ttft_ms`.
* **`"stream_format": "sse"`:** server-sent events as the model produces them:
  `task.stream.event` per chunk, then `task.stream.done` with the full result,
  then `data: [DONE]`.
* Any other non-null `stream_format` → HTTP 400. The `Accept` header is ignored.
  Only the top-level `body.stream_format` is read; putting it inside
  `request` is ignored. [3][5][6]
* `include_artifacts` (top-level boolean, default `false`) controls whether
  per-chunk artifacts are serialized. It must be **top-level**; nested inside
  `request` it is not read. [5][15]

### 2.3 The `include_artifacts` trap (critical for `cls`)

`qwen_audio_jev` emits **no** text and **no** audio. Its per-160 ms output is a
custom artifact (`qwen_audio_jev.decision`, kind `custom`) appended to each
stream event. But the serializer writes an event's `artifacts` array only when
`include_artifacts` is true, and the framework drops events that have no output
at all. [6][8][15]

Net effect at the default (`include_artifacts: false`):

* JSON mode: `"events": []` and only `result` (which still contains the complete
  step list inside `custom_schema_output.data.steps`).
* SSE mode: no per-step frames at all — just `task.stream.done` and `[DONE]`.
* `ttft_ms` falls back to the whole-request wall time, because no event counted
  as first output.

To see per-160 ms decisions you must send **top-level**
`"include_artifacts": true`. Then each 160 ms step arrives as its own
`task.stream.event` with one artifact, and `ttft_ms` becomes the first-step
latency. [5][6][8][15]

### 2.4 SSE / JSON event and result schemas

Default JSON body (`stream_format` absent):

```json
{
  "events": [
    { "artifacts": [
      { "id": "qwen_audio_jev.decision",
        "kind": "custom",
        "payload": "<Base64 of a JSON step object>",
        "meta": { "schema": "qwen_audio_jev.stream_step.v1" } }
    ], "is_final": false }
  ],
  "result": {
    "custom_schema_output": {
      "schema": "qwen_audio_jev.streaming.v1",
      "data": {
        "model": "qwen-audio-3.1-jev-tiny",
        "sample_rate": 16000,
        "samples": 44800,
        "steps": [ { "step": 1, "end_sample": 2560, "time_seconds": 0.16,
                     "response": { "model": "qwen-audio-3.1-jev-tiny",
                                   "answers": { "q1": { "type": "noul", "noul": 0.42 } } } } ]
      }
    },
    "timing": { "ttft_ms": 41.7 }
  }
}
```

SSE frames (`stream_format: "sse"`):

```text
data: {"type":"task.stream.event","event":{"artifacts":[{"id":"qwen_audio_jev.decision","kind":"custom","payload":"<Base64 JSON step>","meta":{"schema":"qwen_audio_jev.stream_step.v1"}}],"is_final":false}}
data: {"type":"task.stream.done","result":{"custom_schema_output":{"schema":"qwen_audio_jev.streaming.v1","data":{...}},"timing":{"ttft_ms":41.7}}}
data: [DONE]
```

After the stream has started, a failure is
`data: {"type":"error","error":{"message":"..."}}` with HTTP 200 and **no**
`task.stream.done` and no `[DONE]`. A client knows the run succeeded only when it
receives `task.stream.done`. [3][5]

Per-step artifact payload: Base64 of a JSON **string** (not binary), so the
client must Base64-decode and then parse the step:

```json
{"step": 1, "end_sample": 2560, "time_seconds": 0.16,
 "response": {"model": "qwen-audio-3.1-jev-tiny",
              "answers": {"q1": {"type": "noul", "noul": 0.42}}}}
```

The same step object appears in `custom_schema_output.data.steps[]`. If the final
window was partial and `pad_final_chunk: true`, the last step is replaced by one
carrying `padded_samples` and the real `end_sample`/`time_seconds`, with the
same schema. [9]

Final result schema names:

| Schema | Where | Contents |
|---|---|---|
| `qwen_audio_jev.decision.v1` | `/v1/tasks/run` (offline entry) | `data.model`, `data.answers[question_id]` |
| `qwen_audio_jev.stream_step.v1` | `meta.schema` of each per-step artifact | one step object |
| `qwen_audio_jev.streaming.v1` | `custom_schema_output.schema` on a streaming run | `data.model`, `sample_rate`, `samples`, `steps[]` |

[9][3]

### 2.5 Practical notes for this route

* Because audio is a server-side file path, this route is awkward for a
  client-side microphone: the server must already have the WAV. There is no
  upload/multipart variant and no chunked-input variant. [3][5]
* One stream per request; a new stream resets the model's causal state. When the
  combined question/audio context reaches `qwen_audio_jev.context_size`
  (default 2048, max 8192), `process_audio_chunk` throws "context is full; start
  a new stream or increase context_size". Long utterances must be split or the
  context raised. [9]
* A final partial 160 ms window is rejected unless `pad_final_chunk: true`;
  without it the run errors. [9]
* `ttft_ms` in the result is the first artifact output when
  `include_artifacts` is true and an event had output; otherwise it falls back to
  the full wall time. [5][6]
* The route is not batched; `/v1/tasks/batch` is offline-only and requires native
  batching support (not this family's streaming path). [3][5]

---

## 3. `/v1/audio/transcriptions/live` and `/v1/audio/speech/live`

### 3.1 Transport

Both are **full-duplex HTTP/1.1 with a chunked request body and an SSE response** —
not WebSocket, not multipart, not JSON.

* Request body: raw interleaved PCM, sent incrementally (`Transfer-Encoding:
  chunked`). If the server did not receive an incremental body (`body_stream`
  null), the route returns HTTP 400 "live ... requires an incrementally delivered
  body". [3][5]
* All settings are **query parameters**; there is no JSON body. [3]
* Response: `text/event-stream` for transcription/live and for speech/live by
  default. `/v1/audio/speech/live?stream_format=audio` returns raw PCM
  (`application/octet-stream`, chunked) instead of SSE. `response_format=pcm` is
  the only accepted value for speech/live. [3]
* The request ends when the client sends the terminating chunk. Closing without
  it, stalling past the idle timeout, an oversized chunk, or a malformed frame
  surfaces as an SSE `error` event; the endpoint deliberately refuses to emit a
  final `transcript.text.done` for a truncated stream, because that would be
  indistinguishable from the speaker stopping. [3]

Live-ingest limits (server defaults; per-model overrides inherit the rest):

| Key | Default | Meaning |
|---|---:|---|
| `idle_timeout_ms` | 30,000 | longest wait for more data once the reader asks |
| `total_timeout_ms` | 600,000 | wall-clock ceiling checked as the body advances |
| `max_body_bytes` | 512 MiB | received bytes, framing included |
| `max_chunk_bytes` | 8 MiB | largest single declared chunk (must stay > 0) |
| `send_timeout_ms` | 30,000 | `SO_SNDTIMEO` per send, so a non-reading client cannot hold the model open |

`0` disables a bound; negative values are rejected at startup. These apply only
to the live routes. [3][app/server/http.h]

Typical invocation (native client only):

```bash
ffmpeg -i input.wav -ar 16000 -ac 1 -f s16le - | \
  curl -N -X POST -H 'Expect:' -T - \
    'http://127.0.0.1:8080/v1/audio/transcriptions/live?model=<streaming-asr>&sample_rate=16000&channels=1&sample_format=s16le'
```

`-T -` streams stdin; `--data-binary @-` would drain stdin first and turn the
live capture into a file upload. `-H 'Expect:'` avoids curl's 100-continue wait,
which the server does not answer. [3]

### 3.2 What each route actually does

**`POST /v1/audio/transcriptions/live`**

* Requires a model configured `mode: "streaming"`. It builds a `TaskRequest` from
  query params (`model`, `sample_rate`, `channels`, `sample_format`, `language`,
  `prompt`, `busy_timeout_ms`, plus `options`/`chunking_strategy` on
  `/live/details`) and feeds the PCM stream through the model's streaming session
  as chunks arrive. [5]
* Emits ASR-shaped events: `transcript.text.delta`, optional
  `transcript.text.partial`, final `transcript.text.done` with `text` and
  `timing.ttft_ms`. For a `diar` model it emits `diarization.delta` and
  `diarization.done` with `speaker_turns`. [3][5]
* The handler does **not** restrict the task kind, but the success path requires
  a transcript text result; a model that produces no text makes the request fail
  after the stream starts. So it is an ASR/diarization route in practice, not a
  generic task route. [5]
* `/live/details` adds `transcript.words.delta`, `input_audio_buffer.speech_started`
  / `speech_stopped`, `transcript.text.segment`, and a richer final event.

**`POST /v1/audio/speech/live`**

* Requires `mode: "streaming"`; `input` (the text to speak) is required for a TTS
  task and optional for `s2s`/`vc`/`svc` (where it is an optional prompt). [3][5]
* Builds a speech request from query params (`input`, `voice`, `language`,
  `instructions`→`system_prompt`, `reference_text`, `voice_id`,
  `seed`/`temperature`/etc., `response_format=pcm`, `stream_format=sse|audio`,
  `return_text`). It rejects output gain/peak limiting (non-streaming only). [5]
* Emits `speech.audio.delta` (base64 PCM), optionally `speech.text.delta` and
  `speech.text.done` with `return_text=true`, then `speech.audio.done` with a
  timing object (`ttft_ms` is null when audio starts before the input stream
  ends, plus `first_audio_before_input_end`, `request_start_to_first_audio_ms`,
  `input_end_ms`, `overlap_ms`), then `[DONE]`. With `stream_format=audio` it
  writes raw PCM frames instead. [3][5]
* It requires audio output: if the model produces no audio delta, the request
  fails ("live speech model produced no audio delta events"). So a `cls` model
  cannot use it successfully. [5]

### 3.3 Deployment constraints

* The request and response share one connection; that is legal HTTP/1.1 but needs
  a direct connection or a proxy that does not buffer the request. Behind nginx:
  `proxy_http_version 1.1; proxy_request_buffering off; proxy_buffering off;`
  (`proxy_request_buffering off` alone still buffers a chunked body unless the
  upstream is HTTP/1.1). [3]
* A browser cannot drive it: `fetch()` request streaming requires HTTP/2 and is
  half-duplex by specification (the whole request is sent before the response is
  processed). Intended for native clients — `curl`, an `ffmpeg` pipe, or a
  backend service. The docs note a WebSocket transport would suit browsers and
  intermediaries better "and could be added alongside this without changing it". [3]
* SSE responses carry `X-Accel-Buffering: no`; proxies must not buffer. [3][4]

### 3.4 Is the same mechanism usable or planned for arbitrary tasks (`cls`), and is a `tasks/live` route possible/planned?

**Not today.** There is no `/v1/tasks/live` route:

* The OpenAPI path list contains only `/v1/audio/speech/live`,
  `/v1/audio/transcriptions/live`, and `/v1/audio/transcriptions/live/details`. [3]
* The route dispatcher has no such branch; an unknown path returns 404
  `unknown endpoint: /v1/tasks/live`. [7]
* The two live handlers are task-shaped: they build a transcription or speech
  request and emit `transcript.*` / `speech.*` events. They do not emit generic
  task events, artifacts, or a `custom_schema_output`, and they do not expose a
  generic event enum. [5]

**The plumbing is generic, though.** The server already has a chunk-input streaming
path: `run_streaming_model_from(model, request, AudioChunkStream, sink)` plus
`make_pcm_chunk_stream`, used by the live routes. A `/v1/tasks/live` route could
be built on that for any family implementing streaming, but it would be new
routing and a new event contract (for Jev, per-step artifacts with an
`include_artifacts`-style opt-in), not a rebrand of an existing route. [5][8]

**Is it planned?** Nothing in the repository shows a `tasks/live` route or an
open issue for one. The docs' forward-looking statement is about transport, not
about generic tasks: a WebSocket transport "could be added alongside this without
changing it" for live transcription. [3] One open issue (#852) proposes a
front-end-owned machine-readable integration contract, which is relevant to API
stability generally but does not propose a tasks live route. [21]

Also distinguish this from `/v1/audio/transcriptions?stream=true`: that streams
the **output** of an already-uploaded file (the whole recording is sent first);
nothing appears during the upload. It is not live ingest. [3]

---

## 4. Model install path for `qwen_audio_jev`

### 4.1 The catalog entry

`model_specs/qwen_audio_jev.json` (schema v1) is the family/package catalog. Key
fields: [2]

* `family`: `qwen_audio_jev`; `display_name`: "Qwen-Audio-Jev Tiny";
  `tasks`: `["classify"]` (the spec vocabulary; the CLI/HTTP task name is `cls`);
  `modes`: `["offline","streaming"]`; `languages`: `["multilingual"]`;
  `capabilities.classify`: `["scores"]`; runtime tag `gguf`.
* Request options and their types/defaults (see §1.1), plus session options
  `qwen_audio_jev.weight_type` and `qwen_audio_jev.context_size`.
* Packages (three, one per precision), all with `format: gguf`,
  `target_directory: "Qwen-Audio-Jev-GGUF"`, and `strip_prefix:
  "qwen-audio-jev"`:

| Package ID | Precision | Default | Declared file (in the HF repo) |
|---|---|---|---|
| `qwen_audio_jev_tiny_gguf_q8_0` | q8_0 | **yes** | `qwen-audio-jev/qwen-audio-3.1-jev-tiny-q8_0.gguf` |
| `qwen_audio_jev_tiny_gguf_bf16` | bf16 | no | `qwen-audio-jev/qwen-audio-3.1-jev-tiny-bf16.gguf` |
| `qwen_audio_jev_tiny_gguf_f16` | f16 | no | `qwen-audio-jev/qwen-audio-3.1-jev-tiny-f16.gguf` |

* `package_defaults.download`: `{"kind":"huggingface_snapshot","repo":
  "audio-cpp/Audio-Decision","revision":"main","gated":false}`. [2]

The HF repo `audio-cpp/Audio-Decision` has a `qwen-audio-jev/` directory with the
three GGUF files (BF16 1,884,066,848 B; F16 1,884,066,848 B; Q8_0
1,259,948,768 B) plus `LICENSE`, `LICENSE_CODE.txt`, `LICENSE_MEGATRON.txt`,
`README.md`, and `THIRD_PARTY_NOTICES.md`. The GGUF embeds its configuration and
tokenizer resources, so no sidecar download is needed. [19][1]

(An earlier document set pointed readers at a standalone
`audio-cpp/Qwen-Audio-Jev-GGUF` repo; PR #1569 fixed the download/validation
links to the `qwen-audio-jev` directory of `audio-cpp/Audio-Decision`, noting the
model spec already pointed there.) [18][14]

### 4.2 How it is obtained

The server itself does not download models on demand. Installation is done by a
package manager (native `audiocpp_model_manager`, the WebUI Models tab with native
management, or the Python `tools/model_manager_v2.py`), using the spec's package
IDs and download source. [11]

```bash
# native manager (embeds the catalog; exact package ID required)
audiocpp_model_manager install qwen_audio_jev_tiny_gguf_q8_0 --models-root models

# or Python v2
python3 tools/model_manager_v2.py install qwen_audio_jev_tiny_gguf_q8_0 --models-root models
```

Result: `models/Qwen-Audio-Jev-GGUF/qwen-audio-3.1-jev-tiny-q8_0.gguf` (the
`qwen-audio-jev/` prefix is stripped) plus a
`.audiocpp-package-qwen_audio_jev_tiny_gguf_q8_0.json` sidecar recording source
revision/per-file metadata for freshness checks. [11][2]

With native model management enabled on the server, the equivalent HTTP call is:

```bash
curl -X POST http://127.0.0.1:8080/v1/ui/models/install \
  -H 'Content-Type: application/json' \
  -d '{"id":"qwen_audio_jev_tiny_gguf_q8_0"}'
```

Native management is opt-in at build time (`-DAUDIOCPP_BUILD_NATIVE_MODEL_MANAGER=ON`)
and runtime (`--ui-management`); a server without it can still run models from
its configuration. [11]

If you prefer to place the file yourself, download the Q8 GGUF (1.26 GB) to any
path and point the model entry at it; there is no conversion step and no sidecar
requirement. [1][10]

### 4.3 Registering the model entry locally

`server.json` model entries carry `id`, `family`, `path`, `task`, `mode`, and
optional `load_options`/`session_options` (and `model_spec_override`). Example:

```json
{
  "id": "jev-cls",
  "family": "qwen_audio_jev",
  "path": "/opt/models/Qwen-Audio-Jev-GGUF/qwen-audio-3.1-jev-tiny-q8_0.gguf",
  "task": "cls",
  "mode": "offline",
  "session_options": {
    "qwen_audio_jev.weight_type": "q8_0",
    "qwen_audio_jev.context_size": "2048"
  }
}
```

`path` may be the GGUF file or a directory containing it (the repo's example uses
a bare file for a single-GGUF family). `task` is `cls` (the spec's canonical name
is `classify`; the task vocabulary maps them). `mode` is `offline` or `streaming`
and selects the execution path described in §1.4. [4][9]

For the streaming route you can either register a second entry with
`"mode": "streaming"` (and use `/v1/tasks/stream`), or register one streaming
entry and use `/v1/tasks/run` (which then returns `streaming.v1` with all steps).
[4][5]

If the server cannot resolve the family spec, it fails with an actionable error:
provide `--model-spec-override`, install `model_specs/qwen_audio_jev.json`,
enable `AUDIOCPP_DEPLOYMENT_BUILD`, or embed the spec in the GGUF. The lookup
order is: explicit `model_spec_override` (a file/directory, or `embedded`) →
local `model_specs/<family>.json` discovered from the cwd and its parents →
compiled deployment catalog → the GGUF's embedded spec. [13] The GGUF published
by this project embeds the schema-v1 spec (the converter passes
`model_specs/qwen_audio_jev.json` to the GGUF converter), so a correctly packaged
GGUF is self-describing. [2][10][14]

Note that model specs are compiled into the binary at build time from
`model_specs/*.json` (`model_specs.inc`); deployment builds include the catalog,
and an external spec file can override it without rebuilding. [12][13]

---

## 5. Version notes

### 5.1 Minimum versions (verified against each tagged release tree)

| Feature / model | First tagged release containing it | Notes |
|---|---|---|
| `/v1/tasks/run`, `/v1/tasks/stream`, `/v1/audio/transcriptions/live` | **v0.9.4** (2026-11-05) | Absent in v0.9.1–v0.9.3 (checked with `git grep` over `app/server` in each tag). |
| `/v1/audio/transcriptions/live/details` | **v0.9.8** (2026-12-08) | Added by the streaming-details PR. |
| `qwen_audio_jev` family, spec, docs, GGUF converter | **v0.9.8** (2026-12-08) | PR #1530 merged 2026-12-03; the spec file is absent in v0.9.7. |

So: **v0.9.8 is the minimum server for the model**; the generic tasks routes are
older (v0.9.4). A v0.9.7 server will not know the family at all. [3][7][20][14]

HEAD is 2026-12-15, seven days after v0.9.8; unreleased commits may change
behaviour. [22]

### 5.2 Relevant change history

* **#849** (merged 2026-10-09): `/v1/tasks/stream` gained SSE opt-in via
  top-level `stream_format:"sse"`; previously the route returned one buffered JSON
  body. It also notes that at the time the route took only a server-local audio
  path, not `audio_base64`, and that a non-`"sse"` `stream_format` now returns
  400 instead of being ignored. [16]
* **#1166** (merged 2026-11-02): added top-level `include_artifacts` for
  `/v1/tasks/stream` (JSON and SSE), default false, so artifact-only events are
  hidden unless asked for. This is the flag that makes `cls` steps visible. [15]
* **#1252** (merged 2026-11-10): `/v1/tasks/run` gained inline `voice_ref`
  (path object / Base64, ≤5 MiB) and `audio_base64` handling was already in the
  shared parser; additive, no breaking change for path users. [17]
* **#1486** (in v0.9.8): machine-readable `server_contract.json` / `GET
  /openapi.json`, with `api.md` generated from it and CI-checked for staleness. [20]
* **#1477** (in v0.9.8): streaming `/v1/audio/transcriptions/details` and
  `/live/details`. [20]
* **#1530** (2026-12-03): the Jev family, spec, converter, docs and packages. [14]

### 5.3 Breaking changes / compatibility

The v0.9.1–v0.9.8 release notes contain no explicit "breaking change" section
for these routes. Observable behaviour changes to be aware of:

* `/v1/tasks/stream` with a `stream_format` other than `"sse"`/`null` now returns
  400 (previously the field was ignored). Clients sending typos will start
  getting errors. [16][3]
* `/v1/tasks/stream` **silently ignores** `audio_base64` (it is read only by the
  `/v1/tasks/run` handler); a client that moves a working `/v1/tasks/run` body to
  `/v1/tasks/stream` without converting `audio_base64` → `audio` gets a request
  with no audio and an error ("streaming audio input mode requires samples in
  audio_input..."). [3][5]
* `include_artifacts` defaults to false, so existing clients see no new fields;
  artifact-only events are suppressed by design. [15]
* `/v1/tasks/run` gained `audio_base64` and inline `voice_ref`; existing path
  requests behave as before. [17]
* The API contract is generated and CI-checked, but it is documentation, not
  runtime validation; model specs and runtime versions can drift. The server
  returns 400 for unknown options with a link to the spec. [3][12]

### 5.4 Open issues

I found **no open issue specifically about streaming `cls` over HTTP**. The
relevant closed work is #849 (SSE on `/v1/tasks/stream`), #1166
(`include_artifacts`), and #1252 (inline `voice_ref`). The main open issue in this
area is #852, "Proposal: front-end-owned machine-readable integration contract"
(open since 2026-10-09), which is about contract ownership, not about a live task
route. [21] Absence of an issue is not proof that no route is planned; it means
there is no public tracker item to cite.

---

## Go/no-go notes for using cls over HTTP

**What works today (v0.9.8+, self-hosted, no library adoption):**

1. **Utterance-level decisions are straightforward.** POST `/v1/tasks/run` with
   `request.audio_base64` (raw Base64 WAV) and `options.decision_type` /
   `criteria` / `question_id`. The response is a `custom_schema_output` with the
   choice/noul/score answer and a wall time. This is the good fit for Bella if
   the turn is already complete when the decision is needed. [3][5][9]
2. **Register the model offline** for that path (`"mode": "offline"`), Q8 default
   package, `context_size` 2048 unless you need more. [2][11]

**What does not give true streaming turn-taking:**

3. `/v1/tasks/stream` is **response** streaming over a fully supplied recording.
   It cannot feed audio incrementally, and `audio_base64` is ignored. So it
   cannot implement barge-in or end-of-utterance detection *while* the user is
   speaking; it can only score 160 ms windows after the whole utterance is on the
   server. [3][5][8]
4. Even then, you must send top-level `include_artifacts: true` to receive the
   per-step artifacts; otherwise the event stream is empty and `ttft_ms` equals
   the full wall time. The full step list is still in
   `custom_schema_output.data.steps`, so a non-streaming client can use the final
   result as an offline replay. [5][6][8][15]
5. There is **no HTTP route** that streams audio incrementally to a generic task
   (`/v1/tasks/live` does not exist), and the live routes are ASR/speech-shaped
   and would fail for a `cls` model (no transcript text / no audio output). [3][7][5]
   A true incremental loop therefore needs one of: a new server route/WebSocket
   (not present), the in-process C++/CLI streaming API (`start_stream`,
   `process_audio_chunk`, `finish_stream`), or an upstream addition. [9]

**Operational caveats:**

6. Partial final window: without `pad_final_chunk: true`, a streaming run whose
   audio length is not a multiple of 2560 samples errors. Decide whether the last
   partial window counts. [9]
7. Context: 2048 tokens default (max 8192); streaming throws when the context is
   full and tells you to start a new stream or raise the context. For long
   utterances, chunk the stream deliberately. [9]
8. Docs-vs-code: `audio_base64` data-URI support is documented but the decoder at
   HEAD does not strip the prefix; send raw Base64 and verify. Put
   `include_artifacts`/`stream_format` at the top level of `/v1/tasks/stream`,
   not inside `request`. [3][5]
9. Accuracy context (upstream's own tutorial set, 2026-12-03, RTX 5090, Q8):
   choice 81.54%, yes/no 80.00%, streaming VAD 97.00%, streaming SNR-level
   50.00% (70 windows; F16 48.57%). These are tutorial examples, not a full
   benchmark; streaming SNR is weak relative to VAD. If your end-of-turn logic
   leans on SNR-level outputs, validate on your data before relying on them. [1][14]
10. License: CC BY-NC-SA 4.0 (non-commercial, attribution, share-alike) for the
    upstream checkpoint; the GGUF conversions retain those terms. Check this
    against Bella's distribution model. [1][14]
11. No built-in HTTP authentication; the server has none by default. Expose it
    only behind your own auth/TLS boundary. [3]
12. The model is a single ~1.26 GB Q8 GGUF (BF16/F16 ~1.88 GB) and the family is
    v0.9.8-only; pin the server version and spec together, because older builds
    lack both the route knowledge and the family. [2][11][20]

**Bottom line:** use `/v1/tasks/run` + `audio_base64` for utterance-level
VAD/end-of-turn decisions now. Do **not** expect `/v1/tasks/stream` to be a live
audio pipe: it is an offline replay that emits per-160 ms artifacts, and only
with `include_artifacts: true`. If Bella needs incremental decisions during
speech, the HTTP surface as of this revision does not provide it for `cls`; that
is a product/architecture decision (in-process streaming, or upstream work),
not a client workaround.

---

## Sources (URLs)

[1] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/docs/models/qwen_audio_jev.md — docs/models/qwen_audio_jev.md
[2] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/model_specs/qwen_audio_jev.json — model_specs/qwen_audio_jev.json
[3] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/app/server/api.md — app/server/api.md
[4] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/app/server/README.md — app/server/README.md
[5] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/app/server/runtime.cpp — app/server/runtime.cpp
[6] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/app/server/server_protocol.cpp — app/server/server_protocol.cpp
[7] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/app/server/request_dispatch.h — app/server/request_dispatch.h
[8] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/app/streaming/streaming.cpp — app/streaming/streaming.cpp
[9] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/src/models/qwen_audio_jev/session.cpp — src/models/qwen_audio_jev/session.cpp
[10] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/src/models/qwen_audio_jev/assets.cpp — src/models/qwen_audio_jev/assets.cpp
[11] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/docs/model_manager.md — docs/model_manager.md
[12] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/docs/maintainers/model_specs.md — docs/maintainers/model_specs.md
[13] https://raw.githubusercontent.com/0xShug0/audio.cpp/main/docs/gguf.md — docs/gguf.md
[14] https://github.com/0xShug0/audio.cpp/pull/1530 — PR #1530 Add Qwen-Audio-Jev Tiny support
[15] https://github.com/0xShug0/audio.cpp/pull/1166 — PR #1166 opt-in artifact output to generic task streams
[16] https://github.com/0xShug0/audio.cpp/pull/849 — PR #849 stream /v1/tasks/stream events as SSE
[17] https://github.com/0xShug0/audio.cpp/pull/1252 — PR #1252 inline voice_ref in task requests
[18] https://github.com/0xShug0/audio.cpp/pull/1569 — PR #1569 fix Jev-Tiny GGUF download links
[19] https://huggingface.co/api/models/audio-cpp/Audio-Decision/tree/main/qwen-audio-jev — HF audio-cpp/Audio-Decision qwen-audio-jev tree
[20] https://github.com/0xShug0/audio.cpp/releases/tag/v0.9.8 — Release v0.9.8 notes
[21] https://github.com/0xShug0/audio.cpp/issues/852 — Issue #852 Proposal: front-end-owned machine-readable integration contract
[22] https://github.com/0xShug0/audio.cpp/commit/d6ee955c95e3d48431008e7d927e214c374552df — HEAD d6ee955c (2026-12-15)


