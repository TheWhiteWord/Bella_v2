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
- **Ripple themes** (`ripple_themes.py`, user-selectable in the panel or the
  right-click menu, saved in `ui.json`, **Stone drops** is the default). All
  four share one calm visual family - concentric ripples on dark glass - and
  differ in how they describe the voice:
  - *Stone drops*: every syllable is a stone dropped in water: a soft plop,
    then crest-and-trough rings; louder syllables splash bigger and brighter.
  - *Radial timeline*: a steady train of rings; each ring's thickness and
    brightness is the voice level when it was born (silence nearly vanishes).
  - *Dot ripple field*: a lattice of dots on concentric rings; ripples swell
    the dots as each crest passes (digital water).
  - *Spectrum pond*: six still rings, one per pitch band (low centre -> high
    rim); each ripples in proportion to its band's energy.
- **Same states in every theme:** *listening* = teal rings contracting inward,
  *thinking* = amber rings expanding outward, *speaking* = the voice-driven
  layer (idle = calm still glass). The speaking colour breathes gently around
  rose (hue speed / saturation / wave offset sliders); teal and amber are fixed.
- **Transitions:** layers crossfade (~0.6 s) with the colour. Listening <->
  thinking keeps the rings on screen: their direction glides from inward to
  outward (slow to a hover, then reverse) while teal slides to amber. If the
  ring layer is hidden when the state changes, the rings emerge already
  travelling the right way. Timings: `FADE_SECONDS`, `RING_PERIOD` in
  `wave_math.py`.
- **Voice analysis:** the audio processor now also emits `bands_updated` (six
  log-spaced bands, 120 Hz - 5.5 kHz, normalised per band - `audio_bands.py`).
  `VoiceState` (in `ripple_themes.py`) turns the smoothed level into syllable
  *onsets* (a rise out of a dip, so a held tone is one stone, not a shower).
- **Removed:** the classic sine-ribbon and the ring/ribbon point-morph. They
  live on in the previous patch (0004) if you ever want them as a fifth theme.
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
