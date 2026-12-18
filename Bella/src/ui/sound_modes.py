"""Sound-driven mode decision for the visualizer (Qt-free).

The visualizer decides what to show from the two sound channels alone,
never from the engine's turn logic:

- output level (her voice leaving the speakers) -> SPEAKING, latched
  through short pauses: only OUTPUT_HOLD_S of continuous output silence
  ends it, so mid-turn pauses flatten the wave but keep the line;
- mic level (the user's voice arriving) -> LISTENING, but only while the
  output is quiet — the mic hears the speakers, so echo must never read
  as the user speaking (output wins);
- otherwise IDLE.

LOADING is the one exception: no microphone can say "the models are
still booting", so it is passed in from the engine's trace (WARMUP).

Levels are the AudioProcessor's 0..1 intensity (speech typically
0.3..0.8, silence 0.0).  All timings are tunable constants below.
"""
from __future__ import annotations

from wave_math import VisualMode

OUTPUT_ON = 0.05        # output level that counts as her voice
OUTPUT_OFF = 0.03       # at/below this, output silence accumulates
OUTPUT_ONSET_S = 0.12   # continuous loud output before SPEAKING latches
                        # (rejects short system blips on the monitor tap)
OUTPUT_HOLD_S = 1.5     # continuous output silence that ends SPEAKING —
                        # matches the engine's turn silence: pauses shorter
                        # than this only flatten the wave, the line holds
MIC_ON = 0.05           # mic level that counts as the user speaking
MIC_OFF = 0.03          # at/below this, mic silence accumulates
MIC_HOLD_S = 0.5        # continuous mic silence that ends LISTENING
                        # (bridges the gaps between the user's words)


class SoundModeDecider:
    """Steps the mode from the two sound levels.  ``update`` is called on
    a fixed timer with the latest levels; it returns the mode to show."""

    def __init__(self, output_on: float = OUTPUT_ON, output_off: float = OUTPUT_OFF,
                 output_onset_s: float = OUTPUT_ONSET_S, output_hold_s: float = OUTPUT_HOLD_S,
                 mic_on: float = MIC_ON, mic_off: float = MIC_OFF,
                 mic_hold_s: float = MIC_HOLD_S):
        self.output_on = output_on
        self.output_off = output_off
        self.output_onset_s = output_onset_s
        self.output_hold_s = output_hold_s
        self.mic_on = mic_on
        self.mic_off = mic_off
        self.mic_hold_s = mic_hold_s
        self.reset()

    def reset(self) -> None:
        self._speaking = False      # output latch
        self._onset_t = 0.0         # continuous loud output, toward onset
        self._output_silence_t = 0.0
        self._listening = False     # mic latch
        self._mic_silence_t = 0.0

    def update(self, dt: float, output: float, mic: float,
               loading: bool = False) -> VisualMode:
        dt = max(float(dt), 0.0)
        if loading:
            # boot/warmup: no latching on whatever sound the warmup makes
            self.reset()
            return VisualMode.LOADING

        # --- output channel (her voice) ---
        if output >= self.output_on:
            self._onset_t += dt
            self._output_silence_t = 0.0
            if self._onset_t >= self.output_onset_s:
                self._speaking = True
        elif output <= self.output_off:
            self._onset_t = 0.0
            if self._speaking:
                self._output_silence_t += dt
                if self._output_silence_t >= self.output_hold_s:
                    self._speaking = False
                    self._output_silence_t = 0.0
        # between off and on: hysteresis band, timers hold

        if self._speaking:
            # output wins: the mic hears her speakers (echo), so her voice
            # must never read as the user speaking
            self._listening = False
            self._mic_silence_t = 0.0
            return VisualMode.SPEAKING

        # --- mic channel (the user's voice) ---
        if mic >= self.mic_on:
            self._listening = True
            self._mic_silence_t = 0.0
        elif mic <= self.mic_off and self._listening:
            self._mic_silence_t += dt
            if self._mic_silence_t >= self.mic_hold_s:
                self._listening = False
                self._mic_silence_t = 0.0

        return VisualMode.LISTENING if self._listening else VisualMode.IDLE
