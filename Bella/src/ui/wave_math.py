"""Pure (Qt-free) state, colour and timing logic behind the Bella bubble.

What gets *drawn* for each theme lives in :mod:`ripple_themes`; this module
decides *how much* of each state is showing:

* :class:`StateFader` crossfades the three states (listening, thinking,
  speaking), accumulates the ring phase and glides the ring direction between
  inward (listening) and outward (thinking).
"""
from __future__ import annotations

import colorsys
import enum
import math
from typing import List, Tuple

RGB = Tuple[int, int, int]

# Fixed hues for the two non-speaking states (the app fades to these).
LISTENING_RGB: RGB = (0x5E, 0xE0, 0xD0)  # teal
THINKING_RGB: RGB = (0xF5, 0xB8, 0x4B)   # amber
# Speaking starts from this hue (coral) and drifts with the hue-speed setting.
SPEAKING_BASE_HUE = 0.975
SPEAKING_BASE_SAT = 0.64

FADE_SECONDS = 0.6           # state crossfade (colour and layers)
RING_PERIOD = 1.6            # seconds for one ambient ring to cross the glass


class VisualMode(enum.Enum):
    """What the bubble is showing."""
    IDLE = "idle"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"


# Engine state names (tracer "state" events) -> visual mode.
_STATE_TO_MODE = {
    "WARMUP": VisualMode.IDLE,
    "LISTENING": VisualMode.LISTENING,
    "THINKING": VisualMode.THINKING,
    "SPEAKING": VisualMode.SPEAKING,
}


def mode_for_state(state) -> VisualMode:
    """Map an engine state string to a VisualMode (unknown -> IDLE)."""
    if not isinstance(state, str):
        return VisualMode.IDLE
    return _STATE_TO_MODE.get(state.upper(), VisualMode.IDLE)


def scale_intensity(raw: float, sensitivity: float = 2.0) -> float:
    """Sensitivity curve applied to the 0..1 audio intensity."""
    raw = min(max(float(raw), 0.0), 1.0)
    sensitivity = max(float(sensitivity), 0.1)
    return min(max(raw ** (1.0 / sensitivity), 0.0), 1.0)


def smoothstep(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)


def ease_out(age: float) -> float:
    """Pond-like deceleration: fast start, slow finish (0..1 -> 0..1)."""
    age = min(max(age, 0.0), 1.0)
    return 1.0 - (1.0 - age) ** 2


def hsv_rgb(h: float, s: float, v: float = 1.0) -> RGB:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, min(max(s, 0.0), 1.0), min(max(v, 0.0), 1.0))
    return int(round(r * 255)), int(round(g * 255)), int(round(b * 255))


def blend_rgb(colors: List[RGB], weights: List[float]) -> RGB:
    total = sum(weights)
    if total <= 0:
        return colors[0]
    return tuple(  # type: ignore[return-value]
        int(round(sum(c[i] * w for c, w in zip(colors, weights)) / total))
        for i in range(3))


class StateFader:
    """Crossfades the three states and drives the ambient ring motion.

    Three weights (``listening`` / ``thinking`` / ``speaking``, always summing
    to 1) ease toward the target mode with a ~``fade_seconds`` fade.  The
    *ambient* layer (listening + thinking) shows rings whose direction is
    ``flow``: 0 = inward (listening), 1 = outward (thinking).  ``flow`` is
    derived from the weights, so going listening <-> thinking makes the rings
    slow to a hover and reverse while the colour slides teal <-> amber.  The
    *speaking* layer is driven by the voice (see :mod:`ripple_themes`).
    """

    def __init__(self, fade_seconds: float = FADE_SECONDS):
        self.tau = max(fade_seconds, 0.01) / 3.0
        self.speaking = 1.0       # IDLE counts as the (calm, silent) speaking layer
        self.listening = 0.0
        self.thinking = 0.0
        self.mode = VisualMode.IDLE
        self.phase = 0.0          # accumulated ambient ring phase (ring periods)
        self._flow = 0.0

    @property
    def ambient(self) -> float:
        """Combined weight of the listening + thinking ring layer."""
        return self.listening + self.thinking

    @property
    def flow(self) -> float:
        return self._flow

    def update(self, dt: float, mode: VisualMode) -> None:
        dt = max(dt, 0.0)
        self.mode = mode
        k = 1.0 - math.exp(-dt / self.tau)
        t_speak = 1.0 if mode in (VisualMode.SPEAKING, VisualMode.IDLE) else 0.0
        t_listen = 1.0 if mode is VisualMode.LISTENING else 0.0
        t_think = 1.0 if mode is VisualMode.THINKING else 0.0
        self.speaking += (t_speak - self.speaking) * k
        self.listening += (t_listen - self.listening) * k
        self.thinking += (t_think - self.thinking) * k
        if self.ambient > 1e-3:           # otherwise hold the last direction
            self._flow = self.thinking / self.ambient
        self.phase += (2.0 * self._flow - 1.0) * dt / RING_PERIOD

    # ---- colour -----------------------------------------------------------

    def layer_colors(self, hue: float, saturation: float = 1.0) -> Tuple[RGB, RGB]:
        """``(ambient_rgb, speaking_rgb)``.

        The ambient colour slides teal <-> amber with the ring direction; only
        the speaking colour follows ``hue`` and ``saturation``.
        """
        s = SPEAKING_BASE_SAT * min(max(saturation, 0.0), 1.5)
        ambient = blend_rgb([LISTENING_RGB, THINKING_RGB], [self.listening, self.thinking])
        return ambient, hsv_rgb(SPEAKING_BASE_HUE + hue, s)

    def colors(self, hue: float, saturation: float = 1.0,
               hue_offset: float = 0.25) -> Tuple[RGB, RGB]:
        """Return ``(main, ring_end)`` colours for the current mix (rim and glow)."""
        s = SPEAKING_BASE_SAT * min(max(saturation, 0.0), 1.5)
        speak_main = hsv_rgb(SPEAKING_BASE_HUE + hue, s)
        speak_end = hsv_rgb(SPEAKING_BASE_HUE + hue - hue_offset, s)
        weights = [self.speaking, self.listening, self.thinking]
        main = blend_rgb([speak_main, LISTENING_RGB, THINKING_RGB], weights)
        end = blend_rgb([speak_end, LISTENING_RGB, THINKING_RGB], weights)
        return main, end
