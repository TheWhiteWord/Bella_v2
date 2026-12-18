"""Echo gate: how much of the mic sound is the user, not her echo.

The mic hears her speakers, so while she talks the raw mic level is
echo-dominated and must not read as "the user is speaking".  The gate
answers that question from the two raw signals alone, both tapped in
the visualizer's own process:

- cross-correlate a short mic window against the recent output history
  over a two-sided delay range (the two capture streams have independent
  latencies, so the echo can appear at a negative lag too);
- high normalized correlation -> the mic sound is (a delayed, reverberant
  copy of) her voice -> echo -> the user channel shuts;
- low correlation -> something uncorrelated with her output is at the
  mic -> the user -> the user channel opens;
- once her output has been silent for OUT_SILENCE_S, there is nothing
  left to echo and the channel opens unconditionally (her reverb tail
  still correlates with the history before that, so it stays muted).

The output is a smoothed gain in 0..1 that multiplies the mic level
downstream.  Thresholds are tunable constants; BELLA_ECHO_DEBUG=1 logs
per-analysis (rho, gain, levels) to /tmp/bella_echo_debug.log for tuning
on a real system.
"""
from __future__ import annotations

import os
import time

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

WIN = 4096                    # analysis window, samples (85 ms at 48 kHz)
MAX_DELAY_S = 0.15            # two-sided echo-delay search range
HISTORY_S = 1.0               # output/mic history kept for correlation
RHO_OPEN = 0.45               # correlation at/below which the channel is open
RHO_SHUT = 0.75               # correlation at/above which it is shut
RHO_TAU_S = 0.15              # EMA smoothing of the correlation
GAIN_TAU_S = 0.10             # smoothing of the gain itself
OUT_SILENCE_RMS = 1e-4        # output below this counts as silent
OUT_SILENCE_S = 0.30          # ... for this long -> nothing left to echo
COARSE_STEP = 32              # delay search: coarse step, then refine +-step

_DEBUG_PATH = "/tmp/bella_echo_debug.log"


class EchoGateCore:
    """Qt-free gate core.  Feed raw float32 mono chunks from both taps;
    call :meth:`analyze` on a timer; it returns the current gain."""

    def __init__(self, sample_rate: int = 48000):
        self.sr = sample_rate
        self._win = WIN
        self._max_delay = int(MAX_DELAY_S * sample_rate)
        self._hist = int(HISTORY_S * sample_rate)
        self._out = np.zeros(0, dtype=np.float32)
        self._mic = np.zeros(0, dtype=np.float32)
        self._gain = 1.0
        self._rho = 0.0
        self._out_silence_t = 0.0
        self._last_t: float | None = None

    # ---- inputs (called from the listener threads) ------------------------

    def push_output(self, chunk: np.ndarray) -> None:
        self._out = np.concatenate([self._out, chunk])[-self._hist:]

    def push_mic(self, chunk: np.ndarray) -> None:
        self._mic = np.concatenate([self._mic, chunk])[-self._hist:]

    # ---- analysis (called from the GUI timer) ----------------------------

    def analyze(self, now: float) -> tuple[float, float]:
        """Advance the gate; returns ``(gain, rho)``."""
        dt = now - self._last_t if self._last_t is not None else 0.03
        self._last_t = now
        need = self._win + self._max_delay
        if len(self._mic) < need or len(self._out) < need:
            return self._gain, self._rho      # warming up: stay open

        out_rms = float(np.sqrt(np.mean(self._out[-self._win:] ** 2)))
        if out_rms < OUT_SILENCE_RMS:
            self._out_silence_t += dt
        else:
            self._out_silence_t = 0.0

        if self._out_silence_t >= OUT_SILENCE_S:
            target, rho = 1.0, 0.0             # nothing left to echo
        else:
            rho = self._coherence(self._mic[-self._win:])
            # EMA-smooth rho so syllabic spikes do not flicker the gate
            k = min(1.0, dt / RHO_TAU_S)
            self._rho += (rho - self._rho) * k
            target = float(np.clip((RHO_SHUT - self._rho)
                                   / (RHO_SHUT - RHO_OPEN), 0.0, 1.0))

        k = min(1.0, dt / GAIN_TAU_S)
        self._gain += (target - self._gain) * k
        return self._gain, self._rho

    def _coherence(self, mic_w: np.ndarray) -> float:
        """Max normalized correlation of the mic window against the output
        history over the two-sided delay range (see module docstring)."""
        H_out, H_mic = len(self._out), len(self._mic)
        W = self._win
        best, best_d = 0.0, 0
        for d in range(-self._max_delay, self._max_delay + 1, COARSE_STEP):
            rho = self._rho_at(mic_w, d, H_out, H_mic, W)
            if rho > best:
                best = rho
                best_d = d
        for d in range(max(-self._max_delay, best_d - COARSE_STEP),
                       min(self._max_delay, best_d + COARSE_STEP) + 1):
            best = max(best, self._rho_at(mic_w, d, H_out, H_mic, W))
        return best

    def _rho_at(self, mic_w: np.ndarray, d: int, H_out: int, H_mic: int,
                W: int) -> float:
        # lag d > 0: mic lags output (the physical echo direction) — shift
        # the output segment back by d; lag d < 0: the mic stream runs ahead
        # of the output stream — shift the mic window back by |d| instead.
        if d >= 0:
            mic_seg = mic_w
            out_seg = self._out[H_out - W - d:H_out - d]
        else:
            mic_seg = self._mic[H_mic - W + d:H_mic + d]
            out_seg = self._out[H_out - W:H_out]
        if len(mic_seg) < W or len(out_seg) < W:
            return 0.0
        e_mic = float(np.sqrt(np.sum(mic_seg ** 2))) + 1e-12
        e_out = float(np.sqrt(np.sum(out_seg ** 2))) + 1e-12
        return abs(float(np.dot(mic_seg, out_seg))) / (e_mic * e_out)


class EchoGate(QObject):
    """QObject wrapper: timer-driven analysis emitting ``gain_updated``."""

    gain_updated = Signal(float)

    def __init__(self, parent=None, sample_rate: int = 48000,
                 interval_ms: int = 30, debug: bool = False):
        super().__init__(parent)
        self._core = EchoGateCore(sample_rate)
        self._debug = debug or os.getenv("BELLA_ECHO_DEBUG") == "1"
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self._analyze)

    def add_output_chunk(self, chunk: np.ndarray) -> None:
        self._core.push_output(chunk)

    def add_mic_chunk(self, chunk: np.ndarray) -> None:
        self._core.push_mic(chunk)

    def start(self) -> None:
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()

    def _analyze(self) -> None:
        gain, rho = self._core.analyze(time.monotonic())
        if self._debug:
            try:
                with open(_DEBUG_PATH, "a") as f:
                    f.write(f"{time.time():.3f} rho={rho:.3f} gain={gain:.3f}\n")
            except OSError:
                pass
        self.gain_updated.emit(gain)
