# Bella - Realtime Voice Assistant

Bella is a realtime voice-chat application: it records your speech, transcribes
it, thinks, and talks back — with a live waveform visualizer alongside.

Bella is a pure client: it runs **no models itself**. Chat, text-to-speech and
speech recognition are served by external OpenAI-compatible inference endpoints
(e.g. [llama-swap](https://github.com/mostlygeek/llama-swap) fronting
llama.cpp / audio.cpp servers). Model loading, GPU memory, swapping and
lifecycle management all belong to the inference plane — Bella just connects,
discovers what is available, and uses it.

## Features

- **Endpoint-driven:** connects to any OpenAI-compatible chat, TTS and STT
  endpoints; only lets you select models the endpoint actually exposes
  (`GET /v1/models`)
- **Streaming TTS:** consumes SSE `speech.audio.delta` PCM events and plays
  them as they arrive for low first-word latency (whole-file WAV fallback for
  endpoints without streaming)
- **Remote STT:** recorded clips are transcribed via
  `POST /v1/audio/transcriptions`
- **Sentence chunking:** long responses are synthesized and played chunk by
  chunk, not whole
- **Waveform Visualization:** real-time audio visualization during playback
- **PulseAudio/PipeWire Integration:** native Linux audio I/O

## Getting Started

### Prerequisites

- Python 3.11
- PulseAudio or PipeWire for audio I/O
- A running OpenAI-compatible inference endpoint serving:
  - `POST /v1/chat/completions`
  - `POST /v1/audio/speech` (and optionally `GET /v1/audio/voices`)
  - `POST /v1/audio/transcriptions`

### Installation

1. **Set up the environment** (from the repository root):

   ```bash
   uv sync          # or: pip install -r requirements.txt
   ```

2. **Configure the endpoints:**

   ```bash
   cp .env.example .env
   # then edit .env: base URL, chat/TTS/STT model ids, TTS voice
   ```

   Model ids must match the endpoint's `GET /v1/models` listing. Bella
   validates them at startup and lists what is available if something is off.

3. **Launch the application:**

   ```bash
   python main.py
   ```

### Demo trace panel

For a live view of what the pipeline is doing (listening / thinking /
speaking state, per-stage timings, STT transcripts as clips arrive, TTS
chunk TTFT):

```bash
make demo                 # or: python main.py --panel
```

This opens a terminal panel that follows the trace file the app writes
(`/tmp/bella_trace.jsonl`); it can also be run by hand in any terminal:
`uv run python Bella/src/ui/trace_panel.py`. Tracing is on by default and
never affects the app; set `BELLA_TRACE=0` to disable it.

### Command-Line Options

```bash
python main.py [options]

Options:
  --model MODEL       Chat model id to use (default: BELLA_CHAT_MODEL from .env)
  --sink SINK         PulseAudio sink name for audio output
  --list-devices      List available audio output devices and exit
  --no-visualizer     Do not launch the Bella Voice Visualizer window
  --panel             Open a live trace panel (stage timings and events)
```

## Usage

1. Bella validates the endpoints and speaks a welcome message.
2. Speak when it prints "Waiting for voice..."; a 2-second pause ends your
   turn.
3. Say "exit" to end the session.

## Configuration reference (`.env`)

| Variable | Meaning | Default |
|---|---|---|
| `BELLA_BASE_URL` | Base URL for all services | `http://localhost:8080/v1` |
| `BELLA_CHAT_BASE_URL` | Override for the chat endpoint | — |
| `BELLA_TTS_BASE_URL` | Override for the TTS endpoint | — |
| `BELLA_STT_BASE_URL` | Override for the STT endpoint | — |
| `BELLA_CHAT_MODEL` | Chat model id | — |
| `BELLA_TTS_MODEL` | TTS model id | — |
| `BELLA_TTS_VOICE` | TTS voice name | — |
| `BELLA_TTS_SAMPLE_RATE` | Sample rate of streamed TTS PCM | `24000` |
| `BELLA_STT_MODEL` | Transcription model id | — |
| `BELLA_CHAT_EFFORT` | Chat reasoning effort; `none` disables thinking; unset/`""`/`on`/`auto` leave the model's default (thinking on) | `none` |
| `BELLA_CHAT_REASONING_BUDGET` | Max thinking tokens when thinking is on (llama.cpp `reasoning_budget_tokens`; the server forces the thinking end-tag at expiry). Ignored when effort is `none` | unset |
| `BELLA_STREAM_CHAT` | Stream chat to TTS sentence-by-sentence; `0`/`false`/`off` reverts to full-response waits | `on` |
| `BELLA_TURN_SILENCE` | Seconds of silence that end a turn | `1.5` |

## Components

- **AudioSessionManager:** Manages speech processing sessions
- **BufferedRecorder:** Handles audio recording with VAD
- **RemoteTTS / RemoteSTT:** HTTP clients for the TTS/STT endpoints
  (`src/inference/`)
- **llama_client / chat_manager:** Chat completion flow against the endpoint

## Testing

```bash
# from the repository root
uv sync --group dev     # one-time: install test dependencies
pytest                  # offline suite: unit tests (mocked HTTP) + end-to-end
                        # tests against an in-process mock endpoint

pytest -m live          # against the real endpoint configured in .env
                        # (skips automatically if it is not running)
```

Test layout:

- `tests/inference/` — unit tests for the endpoint config and the TTS/STT
  clients (HTTP mocked at the transport level), end-to-end tests running
  real HTTP round-trips against `mock_endpoint.py`, and the `live` endpoint
  tests
- `tests/ui/` — manual GUI smoke scripts (they open the visualizer window
  and play audio); excluded from automated runs, run them by hand:
  `python tests/ui/test_visualizer.py`

Live tests are deselected by default (see `[tool.pytest.ini_options]` in
`pyproject.toml`) so the standard suite runs fully offline and
deterministically.
