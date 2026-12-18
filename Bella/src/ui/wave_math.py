"""Pure (Qt-free) state, colour, timing and ribbon-math logic behind the
Bella bubble.

Live framework (patch 0005): what gets *drawn* for each theme lives in
:mod:`ripple_themes`; this module decides *how much* of each state is
showing — :class:`StateFader` crossfades the four modes (idle, listening,
thinking, speaking), accumulates the ring phase and glides the ring
direction between inward (listening) and outward (thinking).

Preserved ribbon implementation (ribbon-work, dormant pending
integration as a selectable theme): the one-body drop/stream morph
(:func:`body_profile` and friends), the sine centre line
(:func:`ribbon_centre`), the per-point envelope history, the ploop
retract timing (:func:`retract_rate`) and the ring/ribbon morph
choreography (:class:`RibbonFader`).  Nothing here is wired into the
live widget yet.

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

# Fixed hues for the non-speaking states (the app fades to these).
LISTENING_RGB: RGB = (0x5E, 0xE0, 0xD0)  # teal
IDLE_RGB: RGB = (0xF5, 0xB8, 0x4B)       # amber (ribbon-work idle: outward rings)
LOADING_RGB: RGB = (0xF5, 0xB8, 0x4B)   # amber (boot/warmup; same value as
# IDLE_RGB — the old patch-0005 thinking layer, repurposed as the loading look)
# Speaking starts from this hue (coral) and drifts with the hue-speed setting.
SPEAKING_BASE_HUE = 0.975
SPEAKING_BASE_SAT = 0.64

RIBBON_POINTS = 90
FADE_SECONDS = 0.6           # colour crossfade
GATHER_SECONDS = 0.30        # rings <-> point
EXPAND_SECONDS = 0.38        # point -> ribbon (eased on read)
RETRACT_SECONDS = 0.25       # ribbon -> point at full tip speed (linear in
                             # visual extent, no eased tail); below
                             # RETRACT_SLOW_AT it enters the ploop zone
FLOW_SECONDS = 0.70          # inward <-> outward ring reversal
RING_PERIOD = 1.6            # seconds for one ring to cross the glass
TURN_SILENCE_SECONDS = 2.0   # silence that ends a speaking turn: the line
                             # holds through shorter pauses (they only flatten
                             # the wave) and contracts after this
DOT_HALF = 0.025             # the "point" every transition passes through (diameter units)
LINE_HALF = 0.0035           # half thickness of the ribbon's core stroke (diameter units)
# The ONE body (user-settled model): a single element with two rest
# forms — the drop (circle) and the stream (line).  The line is the
# drop's own material: two straight pipes approach from both sides,
# water starts flowing into them (the drop deforms slightly at the
# contact points — necks form), then the deformation FREEZES and the
# flow drains the drop — the stream extends while the drop shrinks,
# coupled — until the drop is fully drained at full extension and only
# the stream (the line) remains.  The retract runs its OWN variant
# (constants below): it never alters the expand.
BODY_DRAIN_AT = 0.35         # extent where the deformation freezes and the drain starts
BODY_DRAIN_EXP = 1.2         # drain curve
BODY_NECK_P = 3.0            # frozen neck exponents (reached at BODY_DRAIN_AT)
BODY_NECK_Q = 1.5
# Horizontal stretch (the GIF effect, user-picked V1 from
# mocks/preview-stretch-candidates.png): early in the morph the bulge
# spans the whole reach — the circle itself deforms into an oval/lens —
# then concentrates back to width 2r as the line emerges.
# BODY_SPAN_END = 0 would disable the stretch (bulge width stays 2r).
BODY_SPAN_END = 0.70         # extent over which the full-span stretch runs
BODY_SPAN_EXP = 1.0          # span falloff curve
LENS_P = BODY_NECK_P         # bulge taper exponents at full morph
LENS_Q = BODY_NECK_Q
# Retract choreography (user-settled): the drop stays DRAINED while the
# line is long and re-forms only when the line is already close to the
# circle — the visible focus is the circle re-forming, with very little
# line out — and the slew slows only slightly at the end so the
# tube->circle merge stays visible (never a crawl).
RETRACT_REFORM_AT = 0.25     # extent below which the drop swells back on retract
RETRACT_SWELL_EXP = 1.0      # swell curve (1 = linear in extent)
# Ploop timing (user-picked, mocks/preview-ploop-candidates.png row E):
# the slowdown is delayed until the line is ~1.8 circle-widths long (the
# reference sheet's frame-12 length in circle units); the re-form threshold
# above is untouched, so the circle mostly re-forms during the fast phase
# and the last of it settles inside the slowed zone.
RETRACT_SLOW_AT = 0.05       # ploop zone: below this extent the retract slew
RETRACT_PLOOP_RATE = 0.25    # runs at this constant units/s, so the last of
                             # the circle re-form plays slowly enough to see
                             # — finite time (zone / rate), never a crawl
RETRACT_EASE_BAND = 0.05     # band above the zone easing full speed -> ploop rate
RETRACT_BLEND_RATE = 16.0    # per second toward the retract profile (fast:
                             # the drop must stay drained while the line is long)
EXPAND_BLEND_RATE = 6.0      # per second toward the expand profile (gentle:
                             # a mid-morph reversal crossfades, never pops)
LAG_SECONDS = 0.22            # how far behind the ribbon tips trail the centre




class VisualMode(enum.Enum):
    """What the bubble is showing."""
    IDLE = "idle"          # resting: mic open, nobody talking
    LOADING = "loading"   # boot/warmup, until voice recording is ready
    LISTENING = "listening"  # the user is speaking (gated on voice detection)
    SPEAKING = "speaking"    # Bella is talking


# Engine state names (tracer "state" events) -> visual mode.
# THINKING maps to IDLE: the models answer too fast to visualize that
# stage, so the bubble rests while the engine thinks.
_STATE_TO_MODE = {
    "WARMUP": VisualMode.LOADING,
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




# Dormant alternative mapping preserved from ribbon-work (kept for the
# preserved ribbon test suite; not used by mode_for_state).  Differs from
# the live mapping only in WARMUP -> IDLE (ribbon-work had no LOADING mode).
RIBBON_STATE_TO_MODE = {
    "WARMUP": VisualMode.IDLE,
    "LISTENING": VisualMode.LISTENING,
    "THINKING": VisualMode.IDLE,
    "SPEAKING": VisualMode.SPEAKING,
}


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


def body_drop_radius(e: float, s: float, retract_w: float = 0.0) -> float:
    """Radius of the drop at line extent ``e`` (diameter units).

    Expand (``retract_w`` = 0): DOT_HALF while the deformation phase runs,
    then draining to the stream thickness ``s`` as the flow empties it —
    fully drained at full extension.  Retract (``retract_w`` = 1): the
    drop stays drained while the line is long and re-forms only below
    RETRACT_REFORM_AT — when the line is already close to the circle —
    swelling back to DOT_HALF at the point.  ``retract_w`` blends the two
    profiles so reversing direction mid-morph crossfades instead of
    popping."""
    e = min(max(e, 0.0), 1.0)
    if e <= BODY_DRAIN_AT:
        r_expand = DOT_HALF
    else:
        k = ((e - BODY_DRAIN_AT) / (1.0 - BODY_DRAIN_AT)) ** BODY_DRAIN_EXP
        r_expand = DOT_HALF + (s - DOT_HALF) * k
    w = min(max(retract_w, 0.0), 1.0)
    if w <= 0.0:
        return r_expand
    if e >= RETRACT_REFORM_AT:
        r_retract = s
    else:
        k = ((RETRACT_REFORM_AT - e) / RETRACT_REFORM_AT) ** RETRACT_SWELL_EXP
        r_retract = s + (DOT_HALF - s) * k
    return r_expand + (r_retract - r_expand) * w


def body_bulge_halfwidth(e: float, r: float, half_w: float) -> float:
    """Half-width of the bulge: never narrower than the drop radius ``r``,
    stretched toward the full reach early in the morph (the circle deforms
    into an oval/lens before the line emerges)."""
    if BODY_SPAN_END <= 0:
        return r
    span = max(0.0, 1.0 - e / BODY_SPAN_END) ** BODY_SPAN_EXP
    return max(r, half_w * span)


def body_neck_exponents(e: float) -> tuple[float, float]:
    """``(p, q)`` of the bulge taper: the circle (2, 0.5) at rest, easing
    toward the lens/neck shape over the morph, then holding."""
    e = min(max(e, 0.0), 1.0)
    end = BODY_SPAN_END if BODY_SPAN_END > 0 else BODY_DRAIN_AT
    k = min(e / end, 1.0) if end > 0 else 1.0
    return (2.0 + (LENS_P - 2.0) * k, 0.5 + (LENS_Q - 0.5) * k)


def body_profile(e: float, u: np.ndarray, s: float, half_w: float,
                 retract_w: float = 0.0) -> np.ndarray:
    """Per-point half-thickness of the one body at normalised positions
    ``u`` (-1..1 across the reach): the stream thickness ``s`` at the
    sides, the bulge's arc in the middle (half-width from
    :func:`body_bulge_halfwidth` — stretched full-span early in the morph),
    joined by the taper.  ``half_w`` is the reach half-width (diameter
    units); ``retract_w`` blends the expand/retract drop profiles (see
    :func:`body_drop_radius`)."""
    r = body_drop_radius(e, s, retract_w)
    b = body_bulge_halfwidth(e, r, half_w)
    u_drop = min(b / half_w, 1.0) if half_w > 1e-9 else 1.0
    p, q = body_neck_exponents(e)
    v = np.minimum(np.abs(u) / max(u_drop, 1e-9), 1.0)
    drop = np.power(np.clip(1.0 - np.power(v, p), 0.0, 1.0), q)
    return s + (r - s) * drop


def smoothstep(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3.0 - 2.0 * x)




def ease_out(age: float) -> float:
    """Pond-like deceleration: fast start, slow finish (0..1 -> 0..1)."""
    age = min(max(age, 0.0), 1.0)
    return 1.0 - (1.0 - age) ** 2




def smoothstep_inv(y: float) -> float:
    """Inverse of :func:`smoothstep` on [0, 1] (closed form)."""
    y = min(max(y, 0.0), 1.0)
    return 0.5 - math.sin(math.asin(1.0 - 2.0 * y) / 3.0)


def retract_rate(e: float, base: float) -> float:
    """Retract slew speed at extent ``e``: full ``base`` while the line is
    long, easing over RETRACT_EASE_BAND down to a constant RETRACT_PLOOP_RATE
    inside the ploop zone (below RETRACT_SLOW_AT).  The constant floor makes
    the ploop last zone/rate seconds — visible, and finite (no crawl)."""
    if e >= RETRACT_SLOW_AT + RETRACT_EASE_BAND:
        return base
    if e <= RETRACT_SLOW_AT:
        return min(base, RETRACT_PLOOP_RATE)
    k = (e - RETRACT_SLOW_AT) / RETRACT_EASE_BAND
    return RETRACT_PLOOP_RATE + (base - RETRACT_PLOOP_RATE) * k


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
    """Crossfades the states and drives the ambient ring motion.

    Three weights (``listening`` / ``loading`` / ``speaking``) ease toward
    their targets with a ~``fade_seconds`` fade.  The targets are usually
    mode-exclusive (summing to 1), but the sound-driven path can raise
    speaking and listening together — both channels audible at once — and
    each theme then renders its own two looks side by side.  The
    *ambient* layer (listening + loading) shows rings whose direction is
    ``flow``: 0 = inward (listening), 1 = outward (loading).  ``flow`` is
    derived from the weights, so going listening <-> loading makes the rings
    slow to a hover and reverse while the colour slides teal <-> amber.  The
    *speaking* layer is driven by the voice (see :mod:`ripple_themes`).
    IDLE counts as the (calm, silent) speaking layer.
    """

    def __init__(self, fade_seconds: float = FADE_SECONDS):
        self.tau = max(fade_seconds, 0.01) / 3.0
        self.speaking = 1.0       # IDLE counts as the (calm, silent) speaking layer
        self.listening = 0.0
        self.loading = 0.0
        self.mode = VisualMode.IDLE
        self.phase = 0.0          # accumulated ambient ring phase (ring periods)
        self._flow = 0.0

    @property
    def ambient(self) -> float:
        """Combined weight of the listening + loading ring layer."""
        return self.listening + self.loading

    @property
    def flow(self) -> float:
        return self._flow

    def update(self, dt: float, mode: VisualMode) -> None:
        """Mode-exclusive targets (the manual/demo path): one layer at a
        time, IDLE counting as the calm speaking layer."""
        dt = max(dt, 0.0)
        self.mode = mode
        t_speak = 1.0 if mode in (VisualMode.SPEAKING, VisualMode.IDLE) else 0.0
        t_listen = 1.0 if mode is VisualMode.LISTENING else 0.0
        t_load = 1.0 if mode is VisualMode.LOADING else 0.0
        self.update_channels(dt, t_speak, t_listen, t_load)

    def update_channels(self, dt: float, t_speak: float, t_listen: float,
                        t_load: float) -> None:
        """Independent per-channel targets (the sound-driven path): her
        output channel drives the speaking layer, the user's mic channel
        the listening layer, and both may be active at once — each theme
        then shows its own two looks together."""
        dt = max(dt, 0.0)
        k = 1.0 - math.exp(-dt / self.tau)
        self.speaking += (t_speak - self.speaking) * k
        self.listening += (t_listen - self.listening) * k
        self.loading += (t_load - self.loading) * k
        if self.ambient > 1e-3:           # otherwise hold the last direction
            self._flow = self.loading / self.ambient
        self.phase += (2.0 * self._flow - 1.0) * dt / RING_PERIOD

    # ---- colour -----------------------------------------------------------

    def layer_colors(self, hue: float, saturation: float = 1.0) -> Tuple[RGB, RGB]:
        """``(ambient_rgb, speaking_rgb)``.

        The ambient colour slides teal <-> amber with the ring direction; only
        the speaking colour follows ``hue`` and ``saturation``.
        """
        s = SPEAKING_BASE_SAT * min(max(saturation, 0.0), 1.5)
        ambient = blend_rgb([LISTENING_RGB, LOADING_RGB], [self.listening, self.loading])
        return ambient, hsv_rgb(SPEAKING_BASE_HUE + hue, s)

    def colors(self, hue: float, saturation: float = 1.0,
               hue_offset: float = 0.25) -> Tuple[RGB, RGB]:
        """Return ``(main, ring_end)`` colours for the current mix (rim and glow).

        The rim follows her output channel when it is up — during an
        overlap the two layers would otherwise blend to a washed-out
        grey — and the ambient blend otherwise."""
        s = SPEAKING_BASE_SAT * min(max(saturation, 0.0), 1.5)
        speak_main = hsv_rgb(SPEAKING_BASE_HUE + hue, s)
        speak_end = hsv_rgb(SPEAKING_BASE_HUE + hue - hue_offset, s)
        damp = 1.0 - min(1.0, self.speaking)
        weights = [self.speaking, self.listening * damp, self.loading * damp]
        main = blend_rgb([speak_main, LISTENING_RGB, LOADING_RGB], weights)
        end = blend_rgb([speak_end, LISTENING_RGB, LOADING_RGB], weights)
        return main, end


# --------------------------------------------------------------------------
# Preserved from ribbon-work (dormant): the ring<->ribbon morph choreography
# (gather -> point -> expand, ploop retract).  Not wired into the live widget;
# integration as a selectable theme is deferred.
# --------------------------------------------------------------------------
class RibbonFader:
    """Choreographs the bubble's shape and colour across state changes.

    *Shape* is a two-step morph through a point:

    * rings -> ribbon: the rings gather into the centre point
      (``ring_scale`` 1 -> 0, ``GATHER_SECONDS``), then the point stretches
      into the ribbon (``ribbon_extent`` 0 -> 1, ``EXPAND_SECONDS``);
    * ribbon -> rings: the ribbon retracts at constant tip speed (linear
      in visual extent, ``RETRACT_SECONDS`` — no eased tail), then the
      rings emerge.  Interrupting a morph midway simply reverses it from
      where it is, so there are never jumps.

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
        self._ring_lin = 1.0     # linear progress counter; eased on read
        self._rib_lin = 0.0      # expand counter (eased on read)
        self._rib_vis = 0.0      # visual ribbon extent; the retract slews this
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
        return self._rib_vis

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
                self._rib_vis = smoothstep(self._rib_lin)
        else:          # the ribbon shrinks to the point, then the rings emerge
            # full tip speed while the line is long, then the ploop zone:
            # a constant slow rate so the tube->circle re-form stays visible.
            # _rib_lin is synced so an interrupting expand resumes from
            # exactly here.
            self._rib_vis = max(0.0, self._rib_vis - dt * retract_rate(
                self._rib_vis, 1.0 / RETRACT_SECONDS))
            self._rib_lin = smoothstep_inv(self._rib_vis)
            if self._rib_vis <= 0.0:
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
