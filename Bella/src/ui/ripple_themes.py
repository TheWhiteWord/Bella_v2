"""Ripple themes for the Bella bubble (Qt-free).

Every theme turns *time + voice* into a list of simple shapes
(:class:`Ring`, :class:`Dot`, :class:`Glow`, :class:`Curve`) in glass units
(1.0 = the glass radius, centre = 0,0; stroke widths and dot radii are in
bubble-diameter units).  The widget just draws them.  All themes share one
visual family - calm concentric ripples on dark glass:

* *ambient* layer (listening / thinking): rings travelling inward / outward,
* *speaking* layer: ripples driven by the voice, described differently per theme.

Each shape carries ``speak`` (0..1), which picks its colour between the
ambient colour (teal/amber) and the speaking colour.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Union

import numpy as np

from audio_bands import N_BANDS
from wave_math import ease_out

PX = 1.0 / 170.0          # one "reference pixel" in diameter units
DEFAULT_THEME = "stone_drops"


# --------------------------------------------------------------------------
# Shapes
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class Ring:
    radius: float
    alpha: float
    width: float
    speak: float = 0.0


@dataclass(frozen=True)
class Dot:
    x: float
    y: float
    radius: float
    alpha: float
    speak: float = 0.0


@dataclass(frozen=True)
class Glow:
    radius: float
    alpha: float
    speak: float = 0.0


@dataclass(frozen=True, eq=False)
class Curve:
    points: np.ndarray        # (n, 2) in glass units
    alpha: float
    width: float
    speak: float = 0.0


Primitive = Union[Ring, Dot, Glow, Curve]


# --------------------------------------------------------------------------
# Voice analysis
# --------------------------------------------------------------------------

class VoiceState:
    """What the speaking layer knows about the voice right now.

    Fed with the (smoothed) 0..1 level every frame, it detects syllable-like
    *onsets* (a "stone drops"), keeps a steady *emission* history of levels
    (for the timeline theme) and smooths the per-band energies.
    """

    ONSET_MIN_LEVEL = 0.12
    ONSET_RISE = 0.14         # level must rise this far above the recent valley
    ONSET_GAP = 0.14          # s, refractory period
    PEAK_WINDOW = 0.10        # s after an onset in which its size can still grow
    EMIT_PERIOD = 0.16        # s between timeline rings
    KEEP_ONSETS = 3.5
    KEEP_EMISSIONS = 2.0

    def __init__(self):
        self.t = 0.0
        self.level = 0.0
        self.bands: List[float] = [0.0] * N_BANDS
        self.onsets: List[List[float]] = []          # [time, amplitude]
        self.emissions: List[tuple] = []             # (time, level)
        self._valley = 0.0
        self._last_onset = -10.0
        self._last_emit = -10.0

    def update(self, dt: float, level: float,
               bands: Optional[Sequence[float]] = None) -> None:
        dt = max(dt, 0.0)
        self.t += dt
        self.level = min(max(level, 0.0), 1.0)
        # The "valley" follows dips instantly and creeps up slowly, so an onset is
        # a *rise* out of a dip: a held tone fires once, a new syllable fires again.
        if self.level < self._valley:
            self._valley = self.level
        else:
            self._valley += (self.level - self._valley) * min(1.0, dt / 0.6)

        fresh = self.t - self._last_onset
        if (self.level > self.ONSET_MIN_LEVEL and self.level > self._valley + self.ONSET_RISE
                and fresh > self.ONSET_GAP):
            self.onsets.append([self.t, self.level])
            self._last_onset = self.t
            self._valley = self.level * 0.9
        elif self.onsets and fresh < self.PEAK_WINDOW:
            self.onsets[-1][1] = max(self.onsets[-1][1], self.level)

        if self.t - self._last_emit >= self.EMIT_PERIOD:
            self.emissions.append((self.t, self.level))
            self._last_emit = self.t

        target = list(bands) if bands is not None and len(bands) == N_BANDS \
            else [self.level] * N_BANDS
        k = min(1.0, dt * 14.0)
        self.bands = [b + (min(max(x, 0.0), 1.0) - b) * k
                      for b, x in zip(self.bands, target)]

        self.onsets = [o for o in self.onsets if self.t - o[0] < self.KEEP_ONSETS]
        self.emissions = [e for e in self.emissions if self.t - e[0] < self.KEEP_EMISSIONS]


# --------------------------------------------------------------------------
# Shared building block: the ambient (listening / thinking) rings
# --------------------------------------------------------------------------

def ambient_rings(phase: float, flow: float, count: int = 4) -> List[Ring]:
    """Concentric rings for an accumulated ``phase`` (in ring periods).

    ``flow`` blends the two looks continuously: 0 = listening (born at the
    rim, travelling inward, bright at the rim), 1 = thinking (born at the
    centre, expanding with pond-like deceleration, bright near the centre).
    The caller advances ``phase`` by ``(2*flow - 1) * dt / RING_PERIOD``, so the
    rings slow to a hover and reverse when the flow changes.  Rings fade to
    nothing at both ends of their travel, so the wrap-around is invisible.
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


class Theme:
    key = ""
    label = ""
    description = ""

    def ambient(self, phase: float, flow: float, w: float) -> List[Primitive]:
        return []

    def speaking(self, voice: VoiceState, w: float) -> List[Primitive]:
        return []

    def primitives(self, phase: float, flow: float, w_amb: float,
                   voice: VoiceState, w_spk: float) -> List[Primitive]:
        out: List[Primitive] = []
        if w_amb > 0.01:
            out += self.ambient(phase, flow, w_amb)
        if w_spk > 0.01:
            out += self.speaking(voice, w_spk)
        return out


def _gauss(x: float, sigma: float) -> float:
    return math.exp(-(x / sigma) ** 2)


# --------------------------------------------------------------------------
# A. Stone drops
# --------------------------------------------------------------------------

class StoneDrops(Theme):
    key = "stone_drops"
    label = "Stone drops"
    description = ("Every syllable is a stone dropped in the water: a soft plop, then "
                   "crest-and-trough rings. Louder syllables make bigger, brighter splashes.")

    def ambient(self, phase, flow, w):
        out: List[Primitive] = []
        for r in ambient_rings(phase, flow, 4):
            a = r.alpha * 0.85 * w
            out.append(Ring(r.radius, a, r.width))
            out.append(Ring(max(r.radius - r.width * 4.4, 0.03), a * 0.22, r.width * 0.55))
        return out

    def speaking(self, voice, w):
        out: List[Primitive] = []
        for t0, a in voice.onsets:
            dt = voice.t - t0
            life = 1.5 + 0.9 * a
            for j in range(1 + int(a * 2.4)):
                d = dt - 0.17 * j
                if d < 0 or d > life:
                    continue
                age = d / life
                fade = (1 - age) ** 1.3 * min(1.0, age / 0.08) * (1 - 0.22 * j)
                width = (1.0 + 3.0 * a) * (1 - 0.5 * age) * PX
                radius = 0.07 + 0.93 * ease_out(age)
                alpha = fade * (0.35 + 0.65 * a) * w
                out.append(Ring(radius, alpha, width, 1.0))
                out.append(Ring(max(radius - width * 4.4, 0.03), alpha * 0.22 / (0.35 + 0.65 * a),
                                width * 0.55, 1.0))
            if dt < 0.3:                                    # the plop
                out.append(Glow(0.22 * (0.5 + a), 0.8 * (1 - dt / 0.3) * w, 1.0))
        return out


# --------------------------------------------------------------------------
# B. Radial timeline
# --------------------------------------------------------------------------

class RadialTimeline(Theme):
    key = "radial_timeline"
    label = "Radial timeline"
    description = ("A steady train of rings leaves the centre; each ring's thickness and "
                   "brightness is the voice level when it was born. Silence nearly vanishes.")

    def ambient(self, phase, flow, w):
        return [Ring(r.radius, r.alpha * 0.6 * w, (1.2 + 2.2 * r.alpha) * PX)
                for r in ambient_rings(phase, flow, 5)]

    def speaking(self, voice, w):
        out: List[Primitive] = []
        life = 1.6
        for te, level in voice.emissions:
            age = (voice.t - te) / life
            if age < 0 or age > 1:
                continue
            a = level ** 1.3
            alpha = (0.04 + 0.96 * a) * (1 - age) ** 1.1 * min(1.0, age / 0.06) * w
            out.append(Ring(0.05 + 0.95 * ease_out(age), alpha,
                            (0.5 + 5.6 * a * (1 - 0.4 * age)) * PX, 1.0))
        return out


# --------------------------------------------------------------------------
# C. Dot ripple field
# --------------------------------------------------------------------------

def _build_lattice():
    rings = []
    for i in range(1, 10):
        rn = i / 9.6
        n = max(6, int(2 * math.pi * rn * 73 / 8.5))
        ang = 2 * math.pi * np.arange(n) / n + i * 0.37
        rings.append((rn, rn * np.cos(ang), rn * np.sin(ang)))
    return rings


_LATTICE = _build_lattice()


class DotRippleField(Theme):
    key = "dot_field"
    label = "Dot ripple field"
    description = ("A calm lattice of dots on concentric rings. Ripples pass through it and "
                   "swell the dots as each crest goes by - digital water.")

    def primitives(self, phase, flow, w_amb, voice, w_spk):
        w_tot = w_amb + w_spk
        if w_tot < 0.01:
            return []
        amb = ([(r.radius, r.alpha * 0.7 * w_amb) for r in ambient_rings(phase, flow, 3)]
               if w_amb > 0.01 else [])
        spk = []
        if w_spk > 0.01:
            for t0, a in voice.onsets:
                age = (voice.t - t0) / 1.6
                if 0 <= age <= 1:
                    spk.append((0.05 + 0.95 * ease_out(age), a * (1 - age) ** 1.1 * w_spk))
        base_speak = w_spk / w_tot
        presence = min(1.0, w_tot)
        out: List[Primitive] = []
        for rn, xs, ys in _LATTICE:
            ha = sum(a * _gauss(rn - f, 0.085) for f, a in amb)
            hs = sum(a * _gauss(rn - f, 0.085) for f, a in spk)
            h = min(ha + hs, 1.2)
            speak = base_speak if (ha + hs) < 1e-6 else hs / (ha + hs)
            radius = (0.8 + 3.1 * h) * PX
            alpha = min(1.0, (0.16 + 0.84 * min(1.0, 1.25 * h)) * presence)
            out.extend(Dot(float(x), float(y), radius, alpha, speak) for x, y in zip(xs, ys))
        out.append(Dot(0.0, 0.0, 1.6 * PX, 0.5 * presence, base_speak))
        return out


# --------------------------------------------------------------------------
# D. Spectrum pond
# --------------------------------------------------------------------------

_THETA = np.linspace(0.0, 2.0 * math.pi, 97)
_COS, _SIN = np.cos(_THETA), np.sin(_THETA)
_POND_RADII = [0.18 + 0.145 * i for i in range(N_BANDS)]


def _pond_curve(i: int, eps: float, phase: float, alpha: float, speak: float) -> Curve:
    r = _POND_RADII[i] * (1.0 + eps * np.sin((2 + i) * _THETA + phase))
    return Curve(np.stack([r * _COS, r * _SIN], axis=1), alpha, 1.5 * PX, speak)


class SpectrumPond(Theme):
    key = "spectrum_pond"
    label = "Spectrum pond"
    description = ("Six still rings, one per pitch band (low at the centre, high at the "
                   "rim). The voice makes each ring ripple in proportion to its pitch band.")

    def ambient(self, phase, flow, w):
        s = phase % 1.0
        out: List[Primitive] = []
        for i in range(N_BANDS):
            d = abs(((i / (N_BANDS - 1)) - s + 0.5) % 1.0 - 0.5)
            alpha = (0.22 + 0.7 * _gauss(d, 0.16)) * w
            spin = (1 if i % 2 == 0 else -1) * math.pi * (i + 1) * phase
            out.append(_pond_curve(i, 0.012, spin, alpha, 0.0))
        return out

    def speaking(self, voice, w):
        out: List[Primitive] = []
        for i in range(N_BANDS):
            en = voice.bands[i]
            spin = (-1 if i % 2 else 1) * 1.3 * (i + 1) * voice.t
            out.append(_pond_curve(i, 0.085 * en, spin, (0.3 + 0.65 * min(1.0, en * 1.6)) * w, 1.0))
        return out


# --------------------------------------------------------------------------
# E. Ribbon — the one-body drop <-> stream morph
# --------------------------------------------------------------------------

class Ribbon(StoneDrops):
    """Stone-drop rings for loading / listening / rest; the one-body morph
    for speaking is painted by the bubble widget itself (a filled body is
    not expressible as ring/dot/glow/curve primitives), so this theme's
    speaking layer is empty — the widget draws the body instead."""

    key = "ribbon"
    label = "Ribbon"
    description = ("Stone-drop rings while loading and listening; when Bella speaks, "
                   "a single drop stretches into a streaming line that follows her voice.")

    def speaking(self, voice, w):
        return []


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

THEMES: Dict[str, Theme] = {t.key: t for t in
                            (StoneDrops(), RadialTimeline(), DotRippleField(),
                             SpectrumPond(), Ribbon())}


def get_theme(key: str) -> Theme:
    """Theme for ``key``; unknown keys fall back to the default."""
    return THEMES.get(key, THEMES[DEFAULT_THEME])
