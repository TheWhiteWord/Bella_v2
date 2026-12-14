# Bella - Realtime Voice Assistant

Bella is a realtime voice-chat application: it records your speech,
transcribes it, thinks, and talks back — with a live waveform visualizer
alongside. It is a pure client: chat, TTS and STT all run on external
OpenAI-compatible inference endpoints (e.g. llama-swap fronting llama.cpp /
audio.cpp servers). Bella manages no models.

Detailed usage, configuration reference and the component overview live in
[Bella/README.md](Bella/README.md).

## Repository layout

```
Bella/            the application (main.py, src/, tests/, .env config)
Makefile          development workflow entry points
pyproject.toml    project metadata, runtime + dev dependencies, pytest config
uv.lock           locked dependency set (single source of truth)
```

## Development

Prerequisites: Python 3.11 (a `.python-version` pins it), `uv`, and a
running OpenAI-compatible inference endpoint configured in `Bella/.env`
(see `Bella/.env.example`).

```bash
make sync                 # create/update the dev environment (.venv)
make dev                  # run the voice assistant in dev mode
make demo                 # dev mode + live trace panel (stage timings)
make dev ARGS="--sink X" # pass arguments through to the app
make dev-no-visualizer    # run without the visualizer window
make test                 # offline test suite (unit + mocked end-to-end)
make test-live            # tests against the real endpoint in .env
```

`make dev` runs the app in place from this repository against the uv-managed
`.venv` — no build or install step is involved.

## Installation (planned, separate from development)

Running from the repo is the development mode by design. Installing Bella on
a machine as a normal application is a separate, future concern: the app
will be packaged (proper Python package + console entry point) and installed
via its own path (`make install`), leaving the checkout untouched by
anything a user runs.
