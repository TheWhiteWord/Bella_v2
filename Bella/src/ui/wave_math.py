"""Pure (Qt-free) maths behind the Bella bubble.

Everything the bubble draws is computed here so it can be tested offline:

* the speaking *ribbon*: the sine centre line of the old pre-rendered
  PNG frames, drawn as thin stacked strokes (the same visual language
  as the rings) rather than a filled band, driven point-by-point by
  :class:`EnvelopeHistory` so intensity changes sweep from the centre
  outward, and extended/retracted from the centre point by the voice
  (see ``BubbleWidget._audio_extent``),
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
IDLE_RGB: RGB = (0xF5, 0xB8, 0x4B)       # amber (idle: outward rings)
# Speaking starts from this hue (coral) and drifts with the hue-speed setting.
SPEAKING_BASE_HUE = 0.975
SPEAKING_BASE_SAT = 0.64

RIBBON_POINTS = 90
FADE_SECONDS = 0.6           # colour crossfade
GATHER_SECONDS = 0.30        # rings <-> point
EXPAND_SECONDS = 0.38        # point <-> ribbon
FLOW_SECONDS = 0.70          # inward <-> outward ring reversal
RING_PERIOD = 1.6            # seconds for one ring to cross the glass
TURN_SILENCE_SECONDS = 2.0   # silence that ends a speaking turn: the line
                             # holds through shorter pauses (they only flatten
                             # the wave) and contracts after this
DOT_HALF = 0.025             # the "point" every transition passes through (diameter units)
LINE_HALF = 0.0035           # half thickness of the ribbon's core stroke (diameter units)
# The dot->line lens under tension (user-settled force model): the line's
# pull is resisted by the circle's structure.  While the line is closer
# than LENS_YIELD_AT the circle HOLDS its volume — round, full size — and
# only deforms slightly at the contact points, up to a capped tension
# (LENS_HOLD_SHAPE).  Past that distance the tension wins: the circle
# gives in mostly by LOSING VOLUME (height collapses toward the line's own
# thickness) and slightly by growing the deformed area (width stretch,
# capped by LENS_W_MAX) — fully consumed exactly at full extension.
LENS_YIELD_AT = 0.5          # line distance that forces the circle to yield
LENS_HOLD_SHAPE = 0.3        # capped silhouette warp while the circle holds
LENS_VOL_EXP = 1.3           # volume-loss curve during yield
LENS_W_MAX = 0.05            # max extra half-width from the deformed area
LENS_W_EXP = 2.5             # late-acting stretch of the deformed area
# Lens profile h(u) = (1 - |u|^p)^q, u in -1..1 (parametric morph family:
# p shapes the central mass, q the tips).  Both run on k, which blends the
# capped hold-time warp with the full yield warp.
LENS_P0 = 2.0
LENS_P1 = 5.0
LENS_Q0 = 0.5
LENS_Q1 = 1.2
# Tendril: while the pull is close (line extent below TENDRIL_END) the
# leading tips are thin and curved — the line is circle material being
# pulled out; the curvature and thinning heal inward as the line extends,
# and return as the last of the line retracts.
TENDRIL_END = 0.3            # line extent below which the tendril shows
TENDRIL_THIN = 0.7           # tip width reduction at full tendril
TENDRIL_CURVE = 0.015        # tip curvature (diameter units)
LAG_SECONDS = 0.22            # how far behind the ribbon tips trail the centre


class VisualMode(enum.Enum):
    """What the bubble is showing."""
    IDLE = "idle"
    LISTENING = "listening"
    SPEAKING = "speaking"


# Engine state names (tracer "state" events) -> visual mode.  THINKING maps
# to IDLE: the model thinks too fast to capture, so the amber outward rings
# are the idle look and there is no separate thinking state.
_STATE_TO_MODE = {
    "WARMUP": VisualMode.IDLE,
    "LISTENING": VisualMode.LISTENING,
    "THINKING": VisualMode.IDLE,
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
# Per-point envelope lag: 0 at the centre, LAG_SECONDS at the tips, so an
# intensity change is born at the centre and travels outward through the
# ribbon — the wave shows a short history of the sound, not one number.
_POINT_LAG = LAG_SECONDS * np.abs(_T)


def ribbon_amplitude(intensity: float) -> float:
    """Centre-line amplitude (diameter units) for an intensity in 0..1."""
    return 0.006 + 0.31 * min(max(intensity, 0.0), 1.0)


def ribbon_amplitudes(profile) -> np.ndarray:
    """Per-point centre-line amplitudes from per-point intensities (0..1)."""
    p = np.clip(np.asarray(profile, dtype=float), 0.0, 1.0)
    return 0.006 + 0.31 * p


class EnvelopeHistory:
    """A short time-history of the eased audio intensity.

    The ribbon samples this at a per-point lag (0 s at the centre,
    ``LAG_SECONDS`` at the tips).  A loud moment then appears at the centre
    first and sweeps outward, so the ribbon reads as a visible short
    history of the sound instead of one intensity applied uniformly.

    Values are 0..1; time is the caller's monotonic clock (seconds).
    """

    def __init__(self, duration: float = 1.0):
        self._duration = max(float(duration), 0.05)
        self._t = [0.0]
        self._v = [0.0]

    def push(self, t: float, value: float) -> None:
        """Record the intensity at time ``t`` (monotonic; same t overwrites)."""
        v = min(max(float(value), 0.0), 1.0)
        if t <= self._t[-1]:
            self._v[-1] = v
            return
        self._t.append(t)
        self._v.append(v)
        cutoff = t - self._duration
        i = 0
        while i < len(self._t) - 2 and self._t[i] < cutoff:
            i += 1
        if i:
            del self._t[:i]
            del self._v[:i]

    def profile(self, t: float, lags: np.ndarray = _POINT_LAG) -> np.ndarray:
        """Per-point intensities at time ``t``: each point samples the
        past value ``lag`` seconds behind the centre."""
        times = t - lags
        if len(self._t) < 2:
            return np.full_like(times, self._v[0], dtype=float)
        return np.interp(times, self._t, self._v)


def ribbon_half_thickness(intensity: float) -> float:
    """Band half thickness (diameter units); thins slightly when loud."""
    return 0.024 * (1.0 - 0.35 * min(max(intensity, 0.0), 1.0))


def core_lens_yield(e: float) -> float:
    """Tension yield in 0..1: 0 while the line is closer than
    LENS_YIELD_AT (the circle holds its volume), 1 at full extension
    (the circle is fully consumed)."""
    e = min(max(e, 0.0), 1.0)
    return min(max((e - LENS_YIELD_AT) / (1.0 - LENS_YIELD_AT), 0.0), 1.0)


def core_lens_height(e: float) -> float:
    """Central half-height of the lens (diameter units): DOT_HALF while
    the circle holds its volume, collapsing to LINE_HALF as the tension
    wins — the circle gives in by losing volume."""
    y = core_lens_yield(e)
    return DOT_HALF + (LINE_HALF - DOT_HALF) * y ** LENS_VOL_EXP


def core_lens_half_width(e: float) -> float:
    """Half-width of the lens (diameter units): equals the height while
    the circle holds (round), plus a capped elastic stretch of the
    deformed area as it yields."""
    y = core_lens_yield(e)
    return core_lens_height(e) + LENS_W_MAX * y ** LENS_W_EXP


def core_lens_exponents(e: float) -> tuple[float, float]:
    """``(p, q)`` of the lens profile at line extent ``e``.

    ``k`` blends the capped hold-time warp (the circle resists,
    deforming only slightly at the contact points) with the full yield
    warp: ``p`` shapes the central mass, ``q`` the tips.
    """
    e = min(max(e, 0.0), 1.0)
    k = max(LENS_HOLD_SHAPE * min(e / LENS_YIELD_AT, 1.0), core_lens_yield(e))
    p = LENS_P0 + (LENS_P1 - LENS_P0) * k
    q = LENS_Q0 + (LENS_Q1 - LENS_Q0) * k
    return p, q


def core_lens_profile(e: float, u: np.ndarray) -> np.ndarray:
    """Relative half-height of the lens at normalised positions u (-1..1):
    ``(1 - |u|^p)^q`` with the reach-dependent exponents.  At rest this
    is an ellipse (a circle, since height == half-width); late it keeps
    a rounded central mass while the extremities taper to points."""
    p, q = core_lens_exponents(e)
    return np.power(np.clip(1.0 - np.power(np.abs(u), p), 0.0, 1.0), q)


def smoothstep(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)


def ribbon_half_width(extent: float, x_margin: float = 0.07) -> float:
    """Half width (diameter units) of the ribbon's reach at ``extent``."""
    full_half = 0.5 - x_margin
    return DOT_HALF + (full_half - DOT_HALF) * min(max(extent, 0.0), 1.0)


def ribbon_centre_at(amplitude, phase: float, extent: float, x,
                     cycles: float = 5.5, x_margin: float = 0.07) -> np.ndarray:
    """The ribbon's centre curve evaluated at absolute ``x`` positions
    (0..1 across the widget) — the same curve ``ribbon_centre`` samples on
    its own grid.  The lens uses this to ride the line's wave over its own
    (lagging) reach instead of drawing a second wave.  Positions beyond
    the reach flatten to the centre (the envelope clips at the tips).
    ``amplitude`` may be a scalar or a per-point array on the ``_U`` grid.
    """
    full_half = 0.5 - x_margin
    half_w = ribbon_half_width(extent, x_margin)
    cyc = max(cycles * half_w / full_half, 0.05)
    t = (np.asarray(x, dtype=float) - 0.5) / half_w
    u = (t + 1.0) / 2.0
    amp = np.asarray(amplitude, dtype=float)
    a = (np.full_like(u, float(amp)) if amp.ndim == 0
         else np.interp(u, _U, amp))
    env = np.clip(1.0 - t ** 6, 0.0, 1.0)
    return a * env * np.sin(2.0 * math.pi * cyc * u + phase)


def ribbon_centre(amplitude, phase: float, extent: float = 1.0,
                  cycles: float = 5.5, x_margin: float = 0.07):
    """Return ``(x, centre)`` arrays: the sine centre line on its own.

    ``x`` is 0..1 across the widget; ``centre`` holds y offsets (diameter
    units, 0 = centre, down is positive).  ``extent`` (0..1) is how far the
    line reaches: 1 = full width, 0 = the round point (``DOT_HALF``) the
    ring/ribbon transitions pass through; it grows symmetrically from the
    centre.  ``amplitude`` may be a scalar or a per-point array.
    """
    half_w = ribbon_half_width(extent, x_margin)
    x = 0.5 + _T * half_w
    return x, ribbon_centre_at(amplitude, phase, extent, x, cycles, x_margin)


def ribbon_edges(amplitude, phase: float, half_thickness: float,
                 cycles: float = 5.5, x_margin: float = 0.07, extent: float = 1.0):
    """Return ``(x, upper, lower)`` arrays describing the ribbon band.

    The centre line is displaced *vertically* by a sine, exactly as the old
    frame generator did, so steep slopes look thinner.  See
    :func:`ribbon_centre` for the line itself; this adds the band around it.
    """
    x, centre = ribbon_centre(amplitude, phase, extent=extent,
                             cycles=cycles, x_margin=x_margin)
    half = np.maximum(half_thickness * _LENS, 0.0015)
    return x, centre - half, centre + half


# --------------------------------------------------------------------------
# Listening / thinking ripples
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Ring:
    radius: float   # 0..1 of the glass radius
    alpha: float    # 0..1
    width: float    # stroke width in diameter units


def ripple_rings(phase: float, flow: float, count: int = 5) -> List[Ring]:
    """Concentric rings for an accumulated ``phase`` (in ring periods).

    ``flow`` blends the two looks continuously: 0 = listening (rings are born
    at the rim and travel inward, bright at the rim), 1 = thinking (born at the
    centre, expand with pond-like deceleration, bright near the centre).  The
    caller advances ``phase`` by ``(2*flow - 1) * dt / RING_PERIOD`` so rings
    travel inward for flow 0, outward for flow 1, and slow to a hover while
    reversing in between.  Rings fade to nothing at both ends of their travel,
    so the wrap-around is invisible.
    """
    b = min(max(flow, 0.0), 1.0)
    r_min, r_max = 0.06, 0.92
    rings: List[Ring] = []
    for i in range(count):
        u = (phase + i / count) % 1.0
        frac = u * u + ((1.0 - (1.0 - u) ** 2) - u * u) * b
        a_out = (1.0 - u) ** 1.2 * min(1.0, u / 0.12)
        a_in = u ** 1.2 * min(1.0, (1.0 - u) / 0.12)
        alpha = a_in + (a_out - a_in) * b
        w_out = 0.016 - 0.011 * u
        w_in = 0.006 + 0.008 * u
        width = w_in + (w_out - w_in) * b
        rings.append(Ring(r_min + (r_max - r_min) * frac,
                          max(0.0, min(1.0, alpha)), max(width, 0.003)))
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
    """Choreographs the bubble's shape and colour across state changes.

    *Shape* is a two-step morph through a point:

    * rings -> ribbon: the rings gather into the centre point
      (``ring_scale`` 1 -> 0, ``GATHER_SECONDS``), then the point stretches
      into the ribbon (``ribbon_extent`` 0 -> 1, ``EXPAND_SECONDS``);
    * ribbon -> rings: the reverse.  Interrupting a morph midway simply
      reverses it from where it is, so there are never jumps.

    Between the two ring looks nothing collapses: ``flow`` glides from 0
    (inward, listening) to 1 (outward, idle) over ``FLOW_SECONDS``, so the
    rings slow to a hover and reverse.  While the rings are hidden ``flow``
    snaps to the new target.

    *Colour* uses three weights (``ribbon``/``inward``/``outward``, summing to
    1) that ease toward the target mode with a ~``fade_seconds`` fade.
    """

    def __init__(self, fade_seconds: float = FADE_SECONDS):
        self.tau = max(fade_seconds, 0.01) / 3.0
        self.ribbon = 0.0         # starts at rest: idle = amber outward rings
        self.inward = 0.0
        self.outward = 1.0
        self.mode = VisualMode.IDLE
        self._ring_lin = 1.0     # linear progress counters; eased on read
        self._rib_lin = 0.0
        self._flow_lin = 1.0     # outward, matching the idle start
        self.phase = 0.0         # accumulated ring phase (periods)

    # ---- shape ------------------------------------------------------------

    @property
    def ring_scale(self) -> float:
        """0 = rings gathered into the point, 1 = fully spread."""
        return smoothstep(self._ring_lin)

    @property
    def ribbon_extent(self) -> float:
        """0 = the point, 1 = full-width ribbon."""
        return smoothstep(self._rib_lin)

    @property
    def flow(self) -> float:
        """0 = rings travel inward (listening), 1 = outward (idle)."""
        return smoothstep(self._flow_lin)

    def update(self, dt: float, mode: VisualMode) -> None:
        dt = max(dt, 0.0)
        self.mode = mode
        k = 1.0 - math.exp(-dt / self.tau)
        t_ribbon = 1.0 if mode is VisualMode.SPEAKING else 0.0
        t_in = 1.0 if mode is VisualMode.LISTENING else 0.0
        t_out = 1.0 if mode is VisualMode.IDLE else 0.0
        self.ribbon += (t_ribbon - self.ribbon) * k
        self.inward += (t_in - self.inward) * k
        self.outward += (t_out - self.outward) * k

        if t_ribbon:   # rings gather first, then the point opens into the ribbon
            self._ring_lin = max(0.0, self._ring_lin - dt / GATHER_SECONDS)
            if self._ring_lin <= 0.02:
                self._rib_lin = min(1.0, self._rib_lin + dt / EXPAND_SECONDS)
        else:          # the ribbon shrinks to the point, then the rings emerge
            self._rib_lin = max(0.0, self._rib_lin - dt / EXPAND_SECONDS)
            if self._rib_lin <= 0.02:
                self._ring_lin = min(1.0, self._ring_lin + dt / GATHER_SECONDS)
            target = 1.0 if t_out else 0.0
            if self.ring_scale < 0.02:
                self._flow_lin = target            # unseen: switch direction for free
            else:
                step = dt / FLOW_SECONDS
                self._flow_lin += max(-step, min(step, target - self._flow_lin))
        self.phase += (2.0 * self.flow - 1.0) * dt / RING_PERIOD

    # ---- colour -----------------------------------------------------------

    def colors(self, hue: float, saturation: float = 1.0,
               hue_offset: float = 0.25) -> Tuple[RGB, RGB]:
        """Return ``(main, ring_end)`` colours for the current mix.

        Listening and idle use fixed colours; only the speaking colour
        follows ``hue``/``saturation``/``hue_offset``.
        """
        s = SPEAKING_BASE_SAT * min(max(saturation, 0.0), 1.5)
        speak_main = hsv_rgb(SPEAKING_BASE_HUE + hue, s)
        speak_end = hsv_rgb(SPEAKING_BASE_HUE + hue - hue_offset, s)
        weights = [self.ribbon, self.inward, self.outward]
        main = blend_rgb([speak_main, LISTENING_RGB, IDLE_RGB], weights)
        end = blend_rgb([speak_end, LISTENING_RGB, IDLE_RGB], weights)
        return main, end
