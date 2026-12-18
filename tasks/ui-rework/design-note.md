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

---

# Modes & themes rework (dev/ui-modes-themes, 2026-12-19, user-settled)

## Modes (was: IDLE / LISTENING / THINKING / SPEAKING)
- **LOADING** (renamed from THINKING, same amber outward rings): shown from
  the first frame at boot and through engine WARMUP, until the mic is ready
  (first LISTENING state). Engine restart (trace truncation) returns to it.
- **THINKING visual retired**: the engine still emits the THINKING trace
  event (the trace panel uses it), but the bubble rests (IDLE) while the
  models think — they answer too fast to visualize the stage.
- **LISTENING gated on the user's voice**: the look is the "I hear you"
  feedback and comes on only while the user speaks. The signal is a new
  `user_speech` trace event emitted by the recorder's existing WebRTC VAD
  (`buffered_recorder.py`): on at speech detection (after its debounce),
  off after 0.5 s continuous silence (`USER_SPEECH_RELEASE_S`), and on
  resets. The UI reads it via `TraceTail.user_speaking`; engine LISTENING
  + user silent maps to IDLE (the resting look, unchanged for now).
- Resting look refinements (what shows while nobody talks) deferred by
  user decision — "one thing at a time".

## Themes (now five)
- The four concentric themes keep their per-theme LOADING (old thinking)
  and LISTENING looks.
- **Ribbon** (5th, `ripple_themes.Ribbon`): stone-drops rings for
  LOADING/LISTENING/rest; the one-body drop<->stream morph for SPEAKING,
  ported from ribbon-work into the live `BubbleWidget` (envelope history,
  onset-gated eased expand over EXPAND_SECONDS, ploop retract at
  RETRACT_RATE=4.0/s — same base speed as ribbon-work's RETRACT_SECONDS).
  The line expands once on voice onset and HOLDS for the whole SPEAKING
  mode — the engine state is the turn signal, so Bella's inter-chunk audio
  gaps only flatten the wave, they never retract the line (ribbon-work's
  fader held the same way; its audio-silence latch was the demo bench's
  turn-end proxy). The retract follows the SOUND, not the state event:
  the engine registers end of delivery when the last PCM reaches the
  player pipe (remote_tts `wait_until_done` = queue.join + fixed 1 s),
  which can precede the audible end by seconds — so after mode-leave a
  tail holds the line while the output tap still hears her voice and
  folds after RETRACT_HOLD_S (0.5 s) of actual silence.
  The dormant `RibbonBubbleWidget` duplicate was removed; `RibbonFader`
  stays preserved in wave_math.py for the deferred rings-gather-into-point
  transition choreography (a later refinement pass with previews).

## Demo (`make ui-demo` -> demo.py)
- Ribbon-work's assessment bench is the template: theme buttons (one per
  theme, key `t` cycles), mode buttons Loading/Speaking/Listening
  (speaking in the middle; keys 1/2/3), auto-cycle, mic checkbox.
- With the mic on, LISTENING and SPEAKING are gated to the user's voice
  (speak -> armed mode on; 0.6 s silence -> rest) — the user mocks both
  sides. Loading is static. Without a mic: manual modes + synthetic voice.

## Known edge cases (deferred)
- Ribbon theme transitions are StateFader crossfades + the latch morph;
  the rings-gather-into-point choreography is not wired yet.

## Gate fixes (2026-12-19, from live-trace diagnosis)
Diagnosed from /tmp/bella_trace.jsonl of a real session; two emission
defects, both fixed additively (no turn/EOU/interrupt logic touched):
- **Monitor mode emitted no user_speech**: promoted barge-in turns run in
  monitor mode while the engine state is LISTENING, so blocking comments
  (interrupt.commit -> promote) showed no voice traces at all — including
  one 7-second utterance in the trace. Monitor mode now emits on voice
  frames with the same 0.5 s release hold (word gaps absorbed).
- **No re-emit within a session**: the signal only fired on the
  voice_detected flip (once per session), so after a mid-turn release the
  gate never re-opened while the user kept talking (Jev holds). Now
  re-emitted on every debounced voice stretch; the helper no-ops while
  unchanged.

## Sound-driven modes (2026-12-18, dev/ui-modes-themes — revert tag: pre-sound-driven-viz)
The visualizer was decoupled from the engine's turn logic. Modes are now
decided from two always-on sound taps in the visualizer's own process:
- **output tap** (sink .monitor, existing) -> SPEAKING, via
  `sound_modes.SoundModeDecider`: 0.12 s onset (rejects system blips),
  1.5 s continuous-silence hold (mid-turn pauses flatten the wave, the
  line holds; matches the engine's turn silence).
- **mic tap** (new `detect_input_source`, env `BELLA_MIC_SOURCE`) ->
  LISTENING, 0.5 s release bridging word gaps. Output wins over mic
  (the mic hears her speakers — echo must not read as the user).
- **LOADING** is the one engine-driven mode (trace WARMUP / boot grace
  15 s) — no microphone can hear "models are booting".
Engine SPEAKING/LISTENING/THINKING states and the recorder's
`user_speech` VAD events no longer drive any mode. The ribbon bubble
follows the mode directly; its turn latch, onset gate and silence tail
(and the temporary debug instrumentation) were removed — they were the
machinery behind the intermittent early fold, a bug class that cannot
occur in this architecture. Demo bench passes `sound_driven=False`.
Tunables: constants in `sound_modes.py`. Slices committed as
e869745 (mic tap), 78d3ce3 (decider), f013bce (ribbon simplification).

## Dual-channel display + echo gate (2026-12-18, dev/ui-modes-themes)
Speaking over each other now shows both channels: while she speaks, the
user's mic level (scaled by the echo gate) paints teal inward rings
under her wave. `echo_gate.py` separates user from echo by
cross-correlating the mic window against the output history over a
two-sided delay range (independent stream latencies); high correlation
= echo = user channel shut, low = user = open; opens unconditionally
after 0.3 s of output silence. Validated on a synthetic scene before
implementation (tests/ui/test_echo_gate.py). Tunables in echo_gate.py;
BELLA_ECHO_DEBUG=1 logs rho/gain to /tmp/bella_echo_debug.log.
Preview: mocks/user-overlay-preview.png. Commits 31161e7 (gate),
<this commit> (wiring + overlay).

## Overlap = each theme's own two layers (2026-12-18, follow-up)
Per user feedback the dual-channel display no longer paints a borrowed
overlay: her output channel raises the theme's own speaking layer, the
user's echo-gated mic channel raises its own listening layer, both may
be active at once (StateFader.update_channels; decider exposes
output_active/mic_active; bubble set_channels). The rim follows her
channel during overlap to avoid a washed-out grey blend. Preview:
mocks/overlap-per-theme-preview.png.

## Demo overspeak view + hue coupling experiment (2026-12-18, demo-only)
BubbleWidget.hue_coupling (default 0, real app unchanged): the user's
echo-gated level tints her speaking colour toward teal during overlap.
The demo bench gained an Overspeak view (key o): both channels mocked
with independent synthetic voices + per-channel sliders + hue tint
checkbox (HUE_TINT 0.45). Preview: mocks/hue-coupling-preview.png.

## Hue coupling as a menu setting (2026-12-18)
UiSettings.hue_coupling (0..1, default off, persisted); right-click menu
submenu Off/Subtle 0.2/Medium 0.45/Strong 0.8; bubble applies it in
apply_settings. Demo overspeak view overrides while on, restores on exit.
