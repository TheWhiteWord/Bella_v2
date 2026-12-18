# Bella UI rework — brief for the external design/implementation model

You are given this repository and asked to deliver a modernized UI for
Bella. You may deliver mockups/designs first and patch files after; this
brief tells you what exists, how it works, what to keep, what to change,
and the hard constraints. Everything here is code-verified — line and
file references are real.

---

## 1. What Bella is

Bella is a realtime voice companion ("her"): a Python 3.11 app that
records the user's speech, transcribes it on a remote STT endpoint,
generates chat replies on a remote LLM endpoint, and speaks them via a
remote TTS endpoint. **All inference runs on external OpenAI-compatible
servers** (a llama-swap front on localhost serving the GPU) — this
process owns no models. The GPU is busy with local LLM inference while
the UI runs, so the UI must be CPU-light.

Repository layout (paths relative to repo root):

```
main.py                  # thin launcher -> Bella/main.py
Bella/main.py            # the headless voice engine (asyncio loop)
Bella/src/
  ui/                    # ALL current UI code lives here (see §2)
  inference/             # remote STT/TTS/chat clients + endpoint config
  llm/                   # chat manager, prompt composer, profile manager
  utility/               # recorder (VAD), turn-taking, tracer, cleaner
Bella/tests/             # pytest suite (463 tests; must stay green)
tasks/                   # per-feature workflow docs (this brief included)
```

Run: `make dev` (engine + visualizer), `make dev-no-visualizer`
(engine only), `make test`.

---

## 2. The current UI — exactly what exists

The UI is a **separate process**: `Bella/main.py` spawns
`Bella/src/ui/bella_visualizer.py` as a subprocess
(`Bella/main.py:928` area — the `__main__` block launches it and
terminates it on exit). The two processes share **no IPC**: the engine
only watches the subprocess's lifetime (closing the visualizer window
triggers app shutdown via SIGINT, `main_interaction_loop`'s
`monitor_visualizer`).

### 2.1 Files and their roles

| file | lines | role |
|---|---|---|
| `Bella/src/ui/bella_visualizer.py` | 281 | Process entry. Detects the PulseAudio/PipeWire **monitor source** for Bella's output sink (`pactl`, honors `BELLA_SINK` env), wires audio → window. |
| `Bella/src/ui/voice_visualizer.py` | 746 | The window: frameless, translucent, always-on-top circular "bubble". `FrameManager` caches pre-rendered PNG wave frames; a 30 FPS `QTimer` render loop picks a frame by audio intensity (amplitude) + elapsed time (phase); PIL hue-shifts the overlay per frame; composites with QPainter; displays via `QLabel.setPixmap`. Context menu (right-click): size submenu, opacity submenu, Always-on-top toggle, Settings…, Exit. Settings dialog (double-click): 4 sliders (hue speed, saturation, wave offset, screen opacity). Drag anywhere to move. |
| `Bella/src/ui/audio_processor.py` | 280 | `AudioProcessor(QObject)`: consumes float32 chunks, computes RMS intensity with exponential smoothing, emits `intensity_updated` Qt signal every 30 ms. |
| `Bella/src/ui/system_audio_listener.py` | 79 | `SystemAudioListener`: spawns `parec` (`--device <monitor> --format=float32le --rate 48000 --channels=1 --latency-msec 10`) and feeds chunks to a callback in a thread. NOTE: it visualizes **Bella's voice output** (system audio monitor), not the microphone. |
| `Bella/src/ui/wave_frame_generator.py` | 331 | OFFLINE tool that pre-renders the wave frames with PIL+numpy (ripple effect on `elements/wave.png`, 24 amplitude steps × 12 phases). Not part of the running app. |
| `Bella/src/ui/wave_frames/` | 276 PNGs, 7.5 MB | The pre-rendered frames (`wave_frame_a{amp}_p{phase}.png`). |
| `Bella/src/ui/elements/` | 4 PNGs | `wave.png` (source art), `screen.png` (overlay), `frame.png`, `wave2.png`. |
| `Bella/src/ui/voice_intensity_meter.py` | 279 | Calibration utility plotting intensity over time with **matplotlib** (the only matplotlib use; NOT in the live visualizer). |
| `Bella/src/ui/trace_panel.py` | 180 | curses terminal trace viewer (opened with `--panel`); not part of the Qt UI. |

Stale docs warning: `Bella/docs/gui/*.md` describe an **old Tkinter
GUI that no longer exists** (Kokoro/Ollama era). Do not trust them;
the PyQt5 bubble described above is the actual UI.

### 2.2 The render loop, and why it is heavy

`VoiceVisualizerWindow._update_animation`
(`voice_visualizer.py:296`) runs at 30 FPS and does per frame:

1. `QPixmap → QImage → numpy → PIL` roundtrip, PIL hue-shift of the
   wave frame (only when wave color is enabled), back to `QImage →
   QPixmap` (`voice_visualizer.py:315-330`).
2. `pixmap.scaled(..., Qt.SmoothTransformation)` — smooth rescale
   every frame.
3. PIL hue-shift + opacity re-application of the screen overlay
   (`screen.png`), another `QImage → QPixmap` roundtrip.
4. QPainter compositing of wave + overlay into a new QPixmap.
5. `QLabel.setPixmap` (full-widget blit).

The overlay hue-shift (steps 3-4) runs every frame even though the hue
moves slowly; the `FrameManager` background loader also calls
`QApplication.processEvents()` from a non-GUI thread, which is unsafe
Qt practice. The frame-lookup approach (276 pre-rendered PNGs, 7.5 MB
of assets) exists to avoid drawing the wave at runtime — a
`QPainter`-drawn waveform (a few hundred points, `numpy`-driven)
would remove the whole frame pipeline, the PNG cache and the PIL
dependency from the live path.

The user LIKES the current wave aesthetic (a smooth, flowing
amplitude-modulated ribbon inside a circular screen; see
`elements/wave.png` and a few `wave_frames/*.png`). Any replacement
must preserve the same *feel*: continuous motion, amplitude tracking
the voice, hue/glow accents — implemented cheaply.

---

## 3. The voice engine (what a fuller UI would talk to)

`Bella/main.py` runs the headless pipeline: record → STT → chat →
(sentence-streamed) TTS → playback, with barge-in interrupt and
Jev-based turn-taking. Relevant to the UI:

- **States**: `LISTENING / THINKING / SPEAKING / WARMUP` are emitted
  as tracer events (`src/utility/tracer.py`, JSONL at
  `/tmp/bella_trace.jsonl`). A status indicator can consume these.
- **Profiles/persona**: `src/llm/profile_manager.py` (`ProfileConfig`)
  — the active persona profile drives prompt selection and TTS voice
  overrides; profile files live under `Bella/profiles/`.
- **Models/voices**: `src/inference/config.py` reads `.env`
  (`BELLA_CHAT_MODEL`, `BELLA_TTS_MODEL`, `BELLA_TTS_VOICE`, flags
  like `BELLA_STREAM_CHAT`, `BELLA_BARGE_IN`).
  `endpoint_config.list_models()` and `RemoteTTS.list_voices()`
  (`src/inference/remote_tts.py`) are async HTTP calls that enumerate
  what the endpoint offers — the natural source for model/voice
  pickers.
- All these are **async** (httpx); the engine loop is asyncio.

---

## 4. What we want (design goals — decided with the product owner)

1. **Modern look**: the bubble restyled — clean typography, coherent
   spacing, contemporary dark/glass aesthetic, tasteful animation.
   Mockups first, please.
2. **Waveform kept, implementation replaced**: keep the flowing-wave
   visual identity but drop the heavy parts (pre-rendered PNG frame
   matrix, per-frame PIL processing, smooth-rescale-per-frame).
   Expected approach: `QPainter` custom painting (a widget's
   `paintEvent`) driven by the existing intensity signal — but any
   well-known lightweight approach with better performance and the
   same effect is acceptable.
3. **Bubble + expandable panel**: the floating bubble stays the
   always-available core; an expandable panel slides out of it for
   status, settings and controls. Bubble themed to the current wave aesthetic; panel themed to a modern dark UI.
4. **Full control in the UI** (currently .env/CLI-only):
   - persona/profile switching (`ProfileConfig`)
   - chat model selection (`endpoint_config.list_models()`)
   - TTS voice selection (`RemoteTTS.list_voices()`)
   - the existing visual settings (size, opacity, always-on-top,
     color/hue parameters)
   - a live status indicator (listening/thinking/speaking)
5. **Better menus**: the right-click list + sliders dialog is the
   current "menu system"; design a proper modern one (context menu
   and/or panel-hosted controls).
6. **Architecture**: you may propose either (a) keep the UI as a
   separate process (as today: crash isolation, but full control
   needs a small IPC — e.g. the engine exposing a localhost control
   endpoint, or a socket), or (b) a single integrated app (Qt hosts
   the asyncio engine). Both are acceptable; state your choice and
   the migration cost clearly. Today's split is documented in §2.

---

## 5. Hard constraints

- **OS/display**: Linux, **Wayland** session (GNOME-class
  compositor). Consequences you must design around:
  - `Qt.FramelessWindowHint` works, but `WindowStaysOnTopHint` is
    compos​itor-dependent and `move()` positioning from code is
    restricted — dragging via mouse events inside the window works
    (the current code does this); programmatic absolute positioning
    does not reliably.
  - No X11-only hacks; no global-shortcut or screen-capture
    assumptions.
- **Stack**: Python 3.11 (`uv` venv, deps declared in
  `pyproject.toml`). PyQt5 today; a migration to **PySide6/Qt6** is
  on the table (see research notes) — if you propose it, keep the
  migration mechanical and call out what changes.
- **Well-known, actively maintained libraries only**; no heavy
  frameworks (no Electron/webview), nothing niche.
- **Performance**: UI must be CPU-light; no per-frame PIL/numpy
  roundtrips, no smooth-rescale per frame; steady 30-60 FPS on a
  modest CPU while the GPU runs LLM inference.
- **Audio**: PulseAudio/PipeWire via `parec` monitor source (keep the
  `BELLA_SINK`/`BELLA_MONITOR_SOURCE` behavior); `webrtcvad` is
  engine-side, not UI.
- **Don't break the engine**: `Bella/main.py` and everything outside
  `src/ui/` is the voice pipeline under test — touch it only where a
  feature requires (e.g. IPC seams), and keep `--no-visualizer`
  working (the engine must run headless).
- **Tests**: `make test` (pytest, 463 tests) must stay green. New UI
  logic that is testable offline (frame math, IPC protocol, config
  mapping) should come with tests.
- **No telemetry/cloud anything** — this is a fully local app.

## 6. Deliverables we expect from you

1. **Mockups** (static or HTML/canvas sketches are fine) for: the
   restyled bubble, the waveform in idle/speaking states, the
   expanded panel, and the menu system.
2. **A short design decision note**: chosen stack (PyQt5 vs PySide6,
   QPainter vs other rendering), architecture (split process vs
   single), and why — referencing the research notes below.
3. **Patch files** (unified diffs against the repo root) implementing
   the approved direction, with the app runnable via `make dev` and
   tests green.

## 7. Research notes (library options — pre-screened, source-cited)

Full write-ups (dates, licenses, last releases, sources) live in
`tasks/ui-rework/research/`:

- `waveform-rendering-options.md` — realtime waveform rendering.
- `ui-toolkit-options.md` — PyQt5 vs PySide6, theming libraries,
  menu patterns, Wayland notes, migration cost.

**Pre-screened conclusions (you may adopt them; justify deviations):**

1. **Stack: migrate PyQt5 → PySide6 6.12 + Qt Widgets.** PyQt5
   5.15.11 is the final PyQt5 release (2024) and Qt 5.15 is EOL;
   PySide6 is LGPL, actively released, has mature Wayland support,
   and the migration is mostly mechanical (the research file details
   the exact diffs: imports, `exec_`→`exec`, enums, signal syntax).
   Qt Quick/QML is the alternative only if you rewrite from scratch —
   for our case `QQuickWidget` embedding is measured *slower* than
   plain `QPainter` for a simple 2D waveform.
2. **Waveform: a custom `QWidget.paintEvent` with `QPainter`** — no
   extra dependency, the standard realtime-scope technique. Key rule
   from the research: downsample to **one min/max vertical segment
   per pixel column** (KDAB-measured: 500k samples naive >2 s vs
   ~9 ms with min/max), reuse preallocated point/path objects, and
   never feed raw sample arrays to `drawPolyline`. pyqtgraph is the
   fallback if you want axes/zoom for less code (extra dependency,
   slower release cadence). matplotlib stays only for the offline
   calibration utility.
3. **Styling: Fusion style + QPalette/QSS** as the baseline modern
   look; theming libraries screened in the research are mostly stale
   or unneeded. Typography/spacing/animation are on you — that is
   the design work.
4. **Wayland**: `QPainter` raster and normal `QWidget`s are safe;
   avoid `QOpenGLWidget`/`ShaderEffect` (GPU is busy with LLM
   inference); `WindowStaysOnTopHint` is compositor-dependent (see
   §5) — prefer keeping the always-on-top behavior best-effort.

## 8. Code reference — endpoints, values, and APIs you will need

Everything below is extracted from the code so you do not have to dig
for it. Module `Bella/src/inference/config.py` is imported as
`config` in the examples.

### 8.1 Environment variables (`.env`, all `Optional` unless noted)

| var | meaning | default / accepted values |
|---|---|---|
| `BELLA_BASE_URL` | shared base URL of the OpenAI-compatible endpoint | `http://localhost:8080/v1` |
| `BELLA_CHAT_BASE_URL` / `BELLA_TTS_BASE_URL` / `BELLA_STT_BASE_URL` | per-service overrides | fall back to `BELLA_BASE_URL` |
| `BELLA_CHAT_MODEL` | chat model id | required for chat (e.g. `qwen-27B-Q2`) |
| `BELLA_CHAT_EFFORT` | reasoning effort | `none` (default) / `on` / `auto` |
| `BELLA_CHAT_REASONING_BUDGET` | max thinking tokens (reasoning on) | int |
| `BELLA_STREAM_CHAT` | stream tokens to TTS sentence-by-sentence | **on** by default |
| `BELLA_EOU` | Jev end-of-utterance turn-taking | **on** by default |
| `BELLA_BARGE_IN` | mic stays live while Bella speaks (interrupt) | **on** by default |
| `BELLA_TTS_MODEL` | TTS model id | required for speech |
| `BELLA_TTS_VOICE` | TTS voice name | required for speech |
| `BELLA_TTS_SAMPLE_RATE` | PCM rate of streamed TTS audio | `24000` |
| `BELLA_STT_MODEL` | STT model id | required |
| `BELLA_TURN_SILENCE` | silence seconds ending a turn | `1.5` |
| `BELLA_SINK` | PulseAudio sink for playback (also handed to the visualizer) | default sink |
| `BELLA_MONITOR_SOURCE` | visualizer monitor override (`auto` = detect) | auto-detect |
| `BELLA_TRACE_FILE` | tracer JSONL path | `/tmp/bella_trace.jsonl` |

Accessors: `config.base_url(service)`, `config.chat_model()`,
`config.chat_effort()`, `config.stream_chat()`, `config.eou()`,
`config.barge_in()`, `config.tts_model()`, `config.tts_voice()`,
`config.tts_sample_rate()`, `config.stt_model()`.

### 8.2 Remote APIs (all `async`, httpx)

| need | call | returns / notes |
|---|---|---|
| enumerate models | `await config.list_models(service)` (`service ∈ {"chat","tts","stt"}` or `None`) | `List[dict]` with `"id"` keys — `GET {base_url}/models` |
| enumerate TTS voices | `await config.list_voices(model_id, "tts")` | sorted `List[str]` — `GET {base_url}/audio/voices?model=<id>`, `[]` on failure |
| speak text | `RemoteTTS(sink_name=None, model=None, voice=None, sample_rate=None)`; `await tts.generate_speech(text, stream=True)` | plays on the sink; `await tts.check()` validates model+voice; `tts.stop()` / `tts.is_stopped` interrupt; `await tts.wait_until_done()` |
| one-shot chat | `await generate_chat_response(user_input, history=None, model=None, timeout=20.0)` (`src/llm/chat_manager.py`) | `str`; `history` = alternating `[user, assistant, ...]` plain strings |
| streaming chat | `stream_chat_response(same args)` | `AsyncIterator[str]` of clean text deltas |

### 8.3 Persona profiles (`src/llm/profile_manager.py`)

- Profile YAMLs live in `Bella/src/config/profiles/` (currently just
  `bella.yaml`); the catalog is `Bella/src/config/prompts.yaml`.
  **Exactly one profile must carry `active: true`** — the composer
  loads that one; 0 or >1 active is a hard load error.
- Profile schema: `name`, `active`, `tts: {model, voice}` (optional
  overrides, null = `.env` default), `selections:` per-category
  persona choices (all optional; see the schema comment inside
  `bella.yaml`).
- `ProfileConfig(profiles_dir=None, catalog_path=None)` loads and
  validates everything. Useful members: `.name` (active profile
  name), `.selections` (`{category: ...}`), `.tts()` →
  `{"model": …, "voice": …}` overrides, `await .validate_tts()`,
  `.warnings()` → `List[str]`.
- Switching persona = flipping `active: true` between profile files
  and re-loading; the engine constructs `ProfileConfig()` once at
  startup. A UI that switches personas therefore needs either an
  engine restart seam or a reload seam — design accordingly.

### 8.4 Trace events (status indicator source)

The engine writes JSON lines to `/tmp/bella_trace.jsonl`
(`BELLA_TRACE_FILE`). Kinds a UI should consume (writer:
`src/utility/tracer.py`, 59 lines — read it for exact JSON shape):

| kind | fields | meaning |
|---|---|---|
| `state` | `state: "WARMUP" \| "LISTENING" \| "THINKING" \| "SPEAKING"` | pipeline state — the status indicator's source |
| `turn.heard` | `text` | user utterance transcribed |
| `chat.chunk` | `index`, `text` (first 80 chars) | sentence handed to TTS |
| `chat.first_token` | timed | first streamed token |
| `warmup.tts` / `warmup.chat` / `warmup.stt` / `warmup.jev` | timed, `model` | startup warmup costs |
| `speaking` | timed, `total_ms` | whole turn spoken |
| `turn.remainder` | `text` | unspoken tail of an interrupted turn |
| `stream.complete` | `complete: bool` | turn finished vs cut |
| `interrupt.discard` / `interrupt.degrade` | — | barge-in events |

### 8.5 UI-side audio contract (keep this shape)

- `SystemAudioListener(monitor_source, sample_rate=48000,
  chunk_size=1024, callback)` — spawns `parec --device <monitor>
  --format=float32le --rate 48000 --channels=1 --latency-msec 10`,
  callback receives `np.float32` arrays in a thread.
- `AudioProcessor(smoothing_factor=0.3, update_interval_ms=30)`:
  `add_audio_chunk(np.ndarray)`, Qt signal
  `intensity_updated(float)` — RMS-based intensity, roughly `[0..1]`,
  emitted every ~30 ms.
- The window applies sensitivity scaling:
  `intensity ** (1 / sensitivity)`, default sensitivity 2.0.
- Monitor detection: `pactl get-default-sink` → find the matching
  `.monitor` source; honors `BELLA_SINK` then
  `BELLA_MONITOR_SOURCE`; falls back to the first `.monitor` found.
- The visualizer visualizes **Bella's own output voice** (the sink
  monitor), not the microphone.

### 8.6 Window facts (current behavior to preserve or improve)

- Exit semantics: the context-menu "Exit" (`_exit_all`) sends
  `SIGTERM` to the *parent* engine process, then closes the window;
  closing the window makes the engine's `monitor_visualizer` loop
  SIGINT itself. Whatever you build must keep "UI closes → app
  exits" working.
- Sizes offered today: 150-400 px; opacities 0-100%; always-on-top is
  a plain window flag toggle; screen overlay opacity is a separate
  slider. Double-click opens settings; right-click opens the menu;
  drag anywhere moves the window.
- `_set_visualizer_size` uses the deprecated
  `QApplication.desktop()` — an easy modernization target.
- `QApplication.processEvents()` is called from the frame-loader
  thread (unsafe) — do not carry that pattern forward.

## 9. Suggested reading order in the repo

1. `Bella/src/ui/voice_visualizer.py` — the window and render loop.
2. `Bella/src/ui/bella_visualizer.py` — process entry and audio wiring.
3. `Bella/src/ui/audio_processor.py` +
   `Bella/src/ui/system_audio_listener.py` — the audio → intensity path
   (keep this contract: `intensity ∈ [0,1]`, 30 ms updates).
4. `Bella/main.py` (the `__main__` block + `main_interaction_loop`
   head) — how the visualizer is launched and why it exists as a
   process.
5. `Bella/src/llm/profile_manager.py`, `Bella/src/inference/config.py`,
   `Bella/src/inference/remote_tts.py` (list_voices) — for the
   full-control features.
6. `Bella/src/ui/wave_frame_generator.py` + `elements/` — the current
   wave aesthetic to preserve.
