"""Pure (Qt-free) maths behind the Bella bubble.

Everything the bubble draws is computed here so it can be tested offline:

* the speaking *ribbon*: a lens-shaped band whose centre line is a sine
  (the same shape the old pre-rendered PNG frames showed),
* the listening / thinking *ripples*: concentric rings that contract inward
  (listening) or expand outward (thinking),
* the :class:`StateFader`, which crossfades between the three looks and their
  colours when the engine state changes.

Coordinates are normalised: ``x`` runs 0..1 across the bubble and ``y``
offsets are in units of the bubble diameter, centred on 0.
"""
from __future__ import annotations

import colorsys
import enum
import math
from dataclasses import dataclass
from typing import List, Tuple

import numpy as np

RGB = Tuple[int, int, int]

# Fixed hues for the two non-speaking states (the app fades to these).
LISTENING_RGB: RGB = (0x5E, 0xE0, 0xD0)  # teal
THINKING_RGB: RGB = (0xF5, 0xB8, 0x4B)   # amber
# Speaking starts from this hue (coral) and drifts with the hue-speed setting.
SPEAKING_BASE_HUE = 0.975
SPEAKING_BASE_SAT = 0.64

RIBBON_POINTS = 90
FADE_SECONDS = 0.4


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


# --------------------------------------------------------------------------
# Speaking ribbon
# --------------------------------------------------------------------------

_U = np.linspace(0.0, 1.0, RIBBON_POINTS + 1)
_T = 2.0 * _U - 1.0
_ENVELOPE = 1.0 - _T ** 6                      # keeps the ends inside the glass
_LENS = np.sqrt(np.clip(1.0 - _T * _T, 0.0, 1.0))  # tapered tips


def ribbon_amplitude(intensity: float) -> float:
    """Centre-line amplitude (diameter units) for an intensity in 0..1."""
    return 0.006 + 0.31 * min(max(intensity, 0.0), 1.0)


def ribbon_half_thickness(intensity: float) -> float:
    """Band half thickness (diameter units); thins slightly when loud."""
    return 0.024 * (1.0 - 0.35 * min(max(intensity, 0.0), 1.0))


def ribbon_edges(amplitude: float, phase: float, half_thickness: float,
                 cycles: float = 5.5, x_margin: float = 0.07):
    """Return ``(x, upper, lower)`` arrays describing the ribbon.

    ``x`` is 0..1 across the widget (inset by ``x_margin``); ``upper`` and
    ``lower`` are y offsets (diameter units, 0 = centre, down is positive).
    The centre line is displaced *vertically* by a sine, exactly as the old
    frame generator did, so steep slopes look thinner.
    """
    centre = amplitude * _ENVELOPE * np.sin(2.0 * math.pi * cycles * _U + phase)
    half = np.maximum(half_thickness * _LENS, 0.0015)
    x = x_margin + (1.0 - 2.0 * x_margin) * _U
    return x, centre - half, centre + half


# --------------------------------------------------------------------------
# Listening / thinking ripples
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Ring:
    radius: float   # 0..1 of the glass radius
    alpha: float    # 0..1
    width: float    # stroke width in diameter units


def ripple_rings(t: float, outward: bool, count: int = 5,
                 period: float = 1.6) -> List[Ring]:
    """Concentric rings at time ``t`` seconds.

    ``outward=True`` (thinking): rings are born at the centre, expand with a
    pond-like deceleration and fade with age.  ``outward=False`` (listening):
    the opposite wave, born at the rim and travelling inward.
    """
    rings: List[Ring] = []
    r_min, r_max = 0.06, 0.92
    for i in range(count):
        age = ((t / period) + i / count) % 1.0
        ease = 1.0 - (1.0 - age) ** 2          # fast start, slow finish
        frac = ease if outward else 1.0 - ease
        radius = r_min + (r_max - r_min) * frac
        fade_in = min(1.0, age / 0.12)
        alpha = max(0.0, min(1.0, (1.0 - age) ** 1.2 * fade_in))
        width = (0.016 - 0.011 * age) if outward else (0.006 + 0.008 * (1.0 - age))
        rings.append(Ring(radius, alpha, max(width, 0.003)))
    return rings


# --------------------------------------------------------------------------
# Colour + crossfade
# --------------------------------------------------------------------------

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
    """Crossfades visual weights and colours between modes.

    Three layers carry a weight: ``ribbon`` (speaking/idle), ``inward``
    (listening) and ``outward`` (thinking).  Weights always sum to 1 and ease
    toward the target mode with a time constant chosen so the fade is ~95 %
    complete after ``fade_seconds``.
    """

    def __init__(self, fade_seconds: float = FADE_SECONDS):
        self.tau = max(fade_seconds, 0.01) / 3.0
        self.ribbon = 1.0
        self.inward = 0.0
        self.outward = 0.0
        self.mode = VisualMode.IDLE

    def update(self, dt: float, mode: VisualMode) -> None:
        self.mode = mode
        k = 1.0 - math.exp(-max(dt, 0.0) / self.tau)
        t_ribbon = 1.0 if mode in (VisualMode.SPEAKING, VisualMode.IDLE) else 0.0
        t_in = 1.0 if mode is VisualMode.LISTENING else 0.0
        t_out = 1.0 if mode is VisualMode.THINKING else 0.0
        self.ribbon += (t_ribbon - self.ribbon) * k
        self.inward += (t_in - self.inward) * k
        self.outward += (t_out - self.outward) * k

    def colors(self, hue: float, saturation: float = 1.0,
               hue_offset: float = 0.25) -> Tuple[RGB, RGB]:
        """Return ``(main, ring_end)`` colours for the current mix.

        Listening and thinking use fixed colours; only the speaking colour
        follows ``hue``/``saturation``/``hue_offset``.
        """
        s = SPEAKING_BASE_SAT * min(max(saturation, 0.0), 1.5)
        speak_main = hsv_rgb(SPEAKING_BASE_HUE + hue, s)
        speak_end = hsv_rgb(SPEAKING_BASE_HUE + hue - hue_offset, s)
        weights = [self.ribbon, self.inward, self.outward]
        main = blend_rgb([speak_main, LISTENING_RGB, THINKING_RGB], weights)
        end = blend_rgb([speak_end, LISTENING_RGB, THINKING_RGB], weights)
        return main, end
