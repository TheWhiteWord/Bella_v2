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
  - State changes crossfade shape *and* colour over ~400 ms (`StateFader`).
- **State source:** the UI tails `/tmp/bella_trace.jsonl` (`trace_status.py`);
  no engine change. If tracing is off, loud audio is treated as speaking.
- **Panel / menu:** double-click the bubble or use the right-click menu.
  Size, opacity, hue speed, saturation, wave offset, screen glow and
  always-on-top persist to `~/.config/bella/ui.json` (`ui_settings.py`).
- **Dragging** uses the compositor's native move (`startSystemMove`), the
  Wayland-correct way, with a manual fallback.

## Not in phase 1 (needs engine work)
- Live switching of chat model / voice: the pickers list what the endpoint
  offers but are read-only. Needs the control socket (phase 2).
- Persona switching: `profile_manager.py` is not on `main` (phase 3).

## Known limits
- Wayland: window position, "always on top" and the panel opening to the
  right of a bubble near the screen's right edge are compositor-dependent.
- Mic-level reactivity during *listening* is not implemented (the visualizer
  only taps Bella's output).

## Try it
`make ui-demo` cycles all states with a synthetic voice (no engine needed).
