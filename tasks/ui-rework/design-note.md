# UI rework — design note (phase 1)

Approved mockups: bubble states, expanded panel, context menu.

## What changed
- **Rendering:** `QPainter` draws the bubble live (`bubble_widget.py`). The 276
  pre-rendered PNG frames, the PIL hue-shift pipeline and the background
  loader thread are no longer used. Static glass sphere is one cached pixmap;
  per frame only vector paths are drawn (~2 ms at 200 px, ~5 ms at 400 px,
  software raster).
- **Toolkit:** PySide6 replaces PyQt5. Pillow/matplotlib moved to the optional
  `tools` dependency group (only offline utilities use them).
- **Looks per state** (`wave_math.py`):
  - *Speaking*: the familiar lens-shaped ribbon with a sine centre line; hue
    drifts (`hue speed`, `saturation`, `wave offset`).
  - *Listening*: fixed teal, concentric rings **contracting inward**.
  - *Thinking*: fixed amber, concentric rings **expanding outward**.
- **Transitions are choreographed, not faded** (`StateFader`):
  - *rings -> ribbon*: the rings gather into a centre point (0.30 s), then the
    point stretches sideways into the ribbon (0.38 s). *ribbon -> rings* is
    the exact reverse: the ribbon retracts to the point, the rings bloom out
    of it.
  - *listening <-> thinking*: the rings never collapse; their direction
    glides from inward to outward over 0.7 s (they slow to a hover, then
    reverse) while the colour slides teal <-> amber.
  - Interrupting a morph reverses it from where it is (no jumps). If the rings
    are hidden when the state changes (e.g. speaking -> thinking) they simply
    emerge already travelling the right way.
  - Colour crossfades alongside the shape (~0.6 s). Timings are the
    `*_SECONDS` constants at the top of `wave_math.py`.
- **State source:** the UI tails `/tmp/bella_trace.jsonl` (`trace_status.py`);
  no engine change. If tracing is off, loud audio is treated as speaking.
- **Panel / menu:** double-click the bubble or use the right-click menu.
  Size, opacity, hue speed, saturation, wave offset, screen glow and
  always-on-top persist to `~/.config/bella/ui.json` (`ui_settings.py`).
- **Dragging** uses the compositor's native move (`startSystemMove`), the
  Wayland-correct way, with a manual fallback.

## Pickers (persona / chat model / voice) — UI side done, backend later
- The panel lists personas (from `src/config/profiles/*.yaml`, names only),
  chat models and TTS voices (from the endpoint) and lets you pick.
- Picks are **session-only and applied on restart**: held in memory
  (`pending_changes.PendingChanges`), never written to disk by the UI. Changed
  pickers get an amber outline plus a "Restart Bella to apply: ..." notice
  with a Discard button. Picking the current value again clears the pick.
- **Hand-off for the backend:** `VoiceVisualizerWindow.pending_changed`
  (Qt signal, payload `PendingChanges`). `payload.to_dict()` uses engine names:
  `{"BELLA_CHAT_MODEL": ..., "BELLA_TTS_VOICE": ..., "profile": <persona name>}`
  (keys present only for pending picks). The UI process has no channel to the
  engine today; wiring that (socket, restart seam, ...) is the open item.
- Findings that may help: chat model is read per turn
  (`endpoint_config.chat_model()`), `PromptConfig()` is rebuilt per chat call,
  `RemoteTTS` is built once at startup.

## Known limits
- Wayland: window position, "always on top" and the panel opening to the
  right of a bubble near the screen's right edge are compositor-dependent.
- Mic-level reactivity during *listening* is not implemented (the visualizer
  only taps Bella's output).

## Try it
`make ui-demo` cycles all states with a synthetic voice (no engine needed).
