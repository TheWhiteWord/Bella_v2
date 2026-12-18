"""The Bella bubble: a dark glass sphere drawn live with QPainter.

The shapes inside the glass come from the selected ripple theme
(:mod:`ripple_themes`); this widget only animates time, feeds the voice and
paints.  The static glass sphere is one cached pixmap, so per frame only a
handful of vector shapes are drawn.
"""
from __future__ import annotations

import math
import os
import time
from typing import Optional, Sequence

import numpy as np

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QWidget

from ripple_themes import Curve, Dot, Glow, Ring, VoiceState, get_theme
from ui_settings import UiSettings
from wave_math import (EXPAND_BLEND_RATE, EXPAND_SECONDS,
                       RETRACT_BLEND_RATE, EnvelopeHistory, StateFader,
                       VisualMode, body_profile, retract_rate,
                       ribbon_amplitudes, ribbon_centre, scale_intensity,
                       smoothstep, smoothstep_inv)

FPS = 30
DRAG_THRESHOLD_PX = 6
GLASS = 0.435            # glass radius as a fraction of the widget diameter
HUE_SWING = 0.08         # speaking colour breathes +-8 % of the hue wheel around rose

# TEMPORARY debug instrumentation (remove after diagnosing the early fold):
# with BELLA_RIBBON_DEBUG=1, log the ribbon's per-frame state so a live
# session can be inspected offline.
_RIBBON_DEBUG = os.getenv("BELLA_RIBBON_DEBUG") == "1"
_RIBBON_DEBUG_PATH = "/tmp/bella_ribbon_debug.log"


def _ribbon_debug_log(msg: str) -> None:
    if not _RIBBON_DEBUG:
        return
    try:
        with open(_RIBBON_DEBUG_PATH, "a") as f:
            f.write(msg + "\n")
    except OSError:
        pass

# --- ribbon path (the "ribbon" theme's speaking look) --------------------
# The one body: a single filled outline around the wave's centre line — the
# drop (circle) at rest, the stream (line) at full extension.  Neon: stacked
# glow strokes (width in diameter units, alpha) drawn under the body.
RIBBON_GLOW_STROKES = ((0.016, 0.16), (0.009, 0.40))
BODY_HALF_MIN_PX = 0.7       # stream half-thickness floor, px
BODY_HALF_UNITS = 0.002      # stream half-thickness, diameter units

# Speaking extent: the wave grows out of the centre point on voice onset
# and then HOLDS for the whole turn — pauses only flatten the wave
# (loudness shapes the amplitude, not the length).  The line contracts
# when her voice actually stops sounding: the engine registers the end of
# delivery when the last PCM is handed to the player pipe, which can be
# seconds before the sound leaves the speakers, so the mode leaving
# SPEAKING starts a tail that holds while the output is still audible and
# folds after RETRACT_HOLD_S of silence.  Intensity at or below
# EXTENT_FLOOR counts as no voice (onset gate / tail silence).
EXTENT_FLOOR = 0.08
RETRACT_HOLD_S = 0.5   # output silence after mode-leave before the line folds
RETRACT_RATE = 4.0     # reach units per second at full retract speed; inside
                       # the ploop zone (retract_rate) it drops to a constant
                       # slow rate so the drop's re-form stays visible


def _qcolor(rgb, alpha: float = 1.0) -> QColor:
    c = QColor(*rgb)
    c.setAlphaF(min(max(alpha, 0.0), 1.0))
    return c


def _mix(a, b, t: float):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


class BubbleWidget(QWidget):
    """Animated bubble. Feed it ``set_intensity`` / ``set_bands`` and ``set_mode``."""

    drag_requested = Signal()
    double_clicked = Signal()
    context_requested = Signal(QPointF)  # global position

    def __init__(self, settings: UiSettings, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._settings = settings
        self._target_intensity = 0.0
        self._intensity = 0.0
        self._bands: Optional[Sequence[float]] = None
        self._mode = VisualMode.LOADING      # boot look: warming up
        self._fader = StateFader()
        self._voice = VoiceState()
        self._theme = get_theme(settings.theme)
        # ribbon path state (advanced only while the ribbon theme is active)
        self._env = EnvelopeHistory()
        self._anim_t = 0.0          # seconds of animation time (drives the wave phase)
        self._audio_extent = 0.0    # speaking: voice-driven reach of the wave
        self._turn_active = False   # the line holds while a turn is live
        self._tail_silence_t = 0.0  # output silence accumulated after mode-leave
        self._extent_level = 0.0    # fast-release follower of the voice, for the onset
        self._expand_t = 0.0        # eased expand progress (0..1 over EXPAND_SECONDS)
        self._retract_w = 0.0       # 0 = expand drop profile, 1 = retract profile
        self._prev_e_eff = 0.0      # last frame's extent, for direction
        self._hue = 0.0
        self._last = time.monotonic()
        self._cache: Optional[QPixmap] = None
        self._cache_key = None
        self._press_pos: Optional[QPointF] = None
        self._dragging = False
        self.apply_settings(settings)

        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / FPS))
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        if _RIBBON_DEBUG:
            try:
                open(_RIBBON_DEBUG_PATH, "w").close()   # fresh log per session
            except OSError:
                pass

    # ---- public API -----------------------------------------------------

    def apply_settings(self, settings: UiSettings) -> None:
        self._settings = settings
        self._theme = get_theme(settings.theme)
        self.setFixedSize(settings.size, settings.size)
        self._cache = None
        self.update()

    @property
    def theme_key(self) -> str:
        return self._theme.key

    def set_intensity(self, raw: float) -> None:
        """Raw 0..1 intensity from the audio processor."""
        self._target_intensity = scale_intensity(raw, self._settings.sensitivity)

    def set_bands(self, bands: Optional[Sequence[float]]) -> None:
        """Per-band 0..1 energies (low -> high pitch) from the audio processor."""
        self._bands = bands

    def set_mode(self, mode: VisualMode) -> None:
        if mode is not self._mode:
            _ribbon_debug_log(f"{time.time():.3f} MODE {self._mode.value} -> {mode.value}")
        self._mode = mode

    @property
    def mode(self) -> VisualMode:
        return self._mode

    # ---- animation ------------------------------------------------------

    def _tick(self) -> None:
        now = time.monotonic()
        dt = min(now - self._last, 0.25)
        self._last = now
        self._advance(dt)
        self.update()

    def _advance(self, dt: float) -> None:
        """Step all animation state by ``dt`` seconds (no repaint, no clock)."""
        self._fader.update(dt, self._mode)
        self._hue = (self._hue + self._settings.hue_speed * dt) % 1.0
        # fast attack, slower release: voice-following without jitter
        rate = 18.0 if self._target_intensity > self._intensity else 7.0
        self._intensity += (self._target_intensity - self._intensity) * min(1.0, dt * rate)
        self._voice.update(dt, self._intensity, self._bands)
        if self._theme.key == "ribbon":
            self._advance_ribbon(dt)

    def _advance_ribbon(self, dt: float) -> None:
        """Step the ribbon path: envelope history, onset latch, extent morph.

        The mode IS the turn: the engine emits SPEAKING when delivery
        starts and leaves it when the turn ends.  So the line expands once
        on voice onset, HOLDS for the whole turn — pauses only flatten the
        wave (the envelope shapes amplitude, not reach).  The retract
        follows the SOUND, not the state event: the engine registers the
        end of delivery when the last PCM reaches the player pipe, which
        can precede the audible end by seconds, so after mode-leave the
        line holds while her voice is still audible and folds after
        RETRACT_HOLD_S of silence.  Ribbon-work held the line the same
        way (its fader pinned the extent to the mode); the audio-silence
        latch there was the demo bench's turn-end proxy, which the live
        engine's state replaces — measured against Bella's own audio gaps
        it retracted mid-turn.
        """
        self._anim_t += dt
        # the ribbon samples this history per point (centre first, tips last)
        self._env.push(self._anim_t, self._intensity)
        # fast-release follower of the voice, for the onset detection
        lrate = 18.0 if self._target_intensity > self._extent_level else 25.0
        self._extent_level += ((self._target_intensity - self._extent_level)
                               * min(1.0, dt * lrate))
        if self._mode is VisualMode.SPEAKING:
            if not self._turn_active and self._extent_level > EXTENT_FLOOR:
                self._turn_active = True       # voice onset: expand once
            self._tail_silence_t = 0.0
            target = 1.0 if self._turn_active else 0.0
        elif self._turn_active:
            # Mode left speaking, but the engine registers the end of
            # delivery when the last PCM reaches the player pipe — her
            # voice can still be sounding for seconds after that
            # (remote_tts.wait_until_done is queue.join() plus a fixed
            # 1 s).  Keep the line while the output is audible; fold only
            # after RETRACT_HOLD_S of actual silence.
            if self._extent_level > EXTENT_FLOOR:
                self._tail_silence_t = 0.0
            else:
                self._tail_silence_t += dt
            if self._tail_silence_t >= RETRACT_HOLD_S:
                self._turn_active = False
            target = 1.0 if self._turn_active else 0.0
        else:
            target = 0.0
        # extend: eased over EXPAND_SECONDS — ribbon-work's approved pacing
        # (the dormant fader eased the point->line stretch with smoothstep).
        # A mid-morph reversal re-syncs the progress, so there is never a
        # jump.  Retract: full-speed slew, then the ploop zone — a constant
        # slow rate so the stream->drop re-form shows.
        if target > self._audio_extent:
            if self._expand_t <= 0.0:
                self._expand_t = smoothstep_inv(min(1.0, self._audio_extent))
            self._expand_t = min(1.0, self._expand_t + dt / EXPAND_SECONDS)
            self._audio_extent = target * smoothstep(self._expand_t)
        else:
            self._expand_t = 0.0
            self._audio_extent = max(target, self._audio_extent - dt * retract_rate(
                self._audio_extent, RETRACT_RATE))
        # body shape direction: the retract has its own drop profile (the
        # drop stays drained while the line is long and re-forms only when
        # the line is close)
        falling = self._audio_extent < self._prev_e_eff - 1e-3
        rate = RETRACT_BLEND_RATE if falling else EXPAND_BLEND_RATE
        self._retract_w += ((1.0 if falling else 0.0) - self._retract_w) \
            * min(1.0, dt * rate)
        self._prev_e_eff = self._audio_extent
        _ribbon_debug_log(
            f"{time.time():.3f} frame mode={self._mode.value} turn={int(self._turn_active)} "
            f"tgt={self._target_intensity:.3f} lvl={self._extent_level:.3f} "
            f"ext={self._audio_extent:.3f} tail={self._tail_silence_t:.2f} target={target:.1f}")

    # ---- painting -------------------------------------------------------

    def _sphere_pixmap(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        key = (self.width(), dpr, round(self._settings.screen_glow, 2))
        if self._cache is not None and self._cache_key == key:
            return self._cache
        d = self.width()
        pm = QPixmap(int(d * dpr), int(d * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = d * 0.46
        c = QPointF(d / 2, d / 2)
        g = QRadialGradient(QPointF(d * 0.35, d * 0.28), d * 0.85)
        g.setColorAt(0.0, QColor("#2b2e44"))
        g.setColorAt(0.55, QColor("#14151f"))
        g.setColorAt(1.0, QColor("#0b0c12"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawEllipse(c, r, r)
        # glass highlight (strength follows the "screen glow" setting)
        p.save()
        p.translate(d * 0.35, d * 0.23)
        p.rotate(-24)
        hl = QColor(255, 255, 255)
        hl.setAlphaF(0.03 + 0.10 * self._settings.screen_glow)
        p.setBrush(hl)
        p.drawEllipse(QPointF(0, 0), d * 0.22, d * 0.10)
        p.restore()
        p.end()
        self._cache, self._cache_key = pm, key
        return pm

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt API)
        d = float(self.width())
        s = self._settings
        f = self._fader
        drift = HUE_SWING * math.sin(2 * math.pi * self._hue)
        main, end = f.colors(drift, s.saturation, s.wave_offset)
        amb_rgb, spk_rgb = f.layer_colors(drift, s.saturation)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(d / 2, d / 2)

        # soft outer glow in the current colour
        glow = QRadialGradient(c, d * 0.5)
        glow.setColorAt(0.80, _qcolor(main, 0.22 * s.screen_glow / 0.4))
        glow.setColorAt(1.00, _qcolor(main, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(c, d * 0.5, d * 0.5)

        p.drawPixmap(0, 0, self._sphere_pixmap())

        # everything animated lives inside the glass
        clip = QPainterPath()
        clip.addEllipse(c, d * GLASS, d * GLASS)
        p.setClipPath(clip)
        shapes = self._theme.primitives(f.phase, f.flow, f.ambient, self._voice, f.speaking)
        for shape in shapes:
            self._paint_shape(p, d, shape, _mix(amb_rgb, spk_rgb, shape.speak))
        if self._theme.key == "ribbon":
            self._paint_ribbon(p, d, spk_rgb)
        p.setClipping(False)

        # rim
        grad = QLinearGradient(0, 0, d, d)
        grad.setColorAt(0.0, _qcolor(main, 0.95))
        grad.setColorAt(1.0, _qcolor(end, 0.95))
        p.setPen(QPen(QBrush(grad), max(1.5, d * 0.0125)))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, d * 0.46, d * 0.46)
        p.end()

    def _paint_shape(self, p: QPainter, d: float, shape, rgb) -> None:
        gr = d * GLASS
        cx = cy = d / 2
        if isinstance(shape, Ring):
            p.setPen(QPen(_qcolor(rgb, shape.alpha), max(shape.width * d, 0.3)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            r = shape.radius * gr
            p.drawEllipse(QPointF(cx, cy), r, r)
        elif isinstance(shape, Dot):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_qcolor(rgb, shape.alpha))
            r = shape.radius * d
            p.drawEllipse(QPointF(cx + shape.x * gr, cy + shape.y * gr), r, r)
        elif isinstance(shape, Glow):
            r = shape.radius * gr
            g = QRadialGradient(QPointF(cx, cy), r)
            g.setColorAt(0.0, _qcolor(rgb, shape.alpha))
            g.setColorAt(1.0, _qcolor(rgb, 0.0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(g))
            p.drawEllipse(QPointF(cx, cy), r, r)
        elif isinstance(shape, Curve):
            poly = QPolygonF([QPointF(cx + x * gr, cy + y * gr) for x, y in shape.points])
            p.setPen(QPen(_qcolor(rgb, shape.alpha), max(shape.width * d, 0.3)))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPolyline(poly)

    # ---- ribbon path (the "ribbon" theme's speaking look) ----------------

    def _paint_ribbon(self, p: QPainter, d: float, rgb) -> None:
        """The one body, painted while speaking or during the retract tail.

        Glow strokes go under the body in the same ink (the body hides them
        where they overlap, so there is no seam).  The line never fades while
        it shrinks; only the re-formed drop at the very end of the retract
        crossfades into the resting look.
        """
        e = self._audio_extent
        if self._mode is not VisualMode.SPEAKING and e <= 0.001:
            return
        alpha = 1.0 if self._mode is VisualMode.SPEAKING else min(1.0, e / 0.15)
        if e > 0.001:
            self._paint_ribbon_glow(p, d, rgb, e, alpha)
        self._paint_body(p, d, rgb, e, alpha)

    def _paint_body(self, p: QPainter, d: float, rgb, e: float,
                    alpha: float = 1.0) -> None:
        """The ONE body: a single filled outline around the wave's centre
        line — the drop (circle) at rest, the stream (line) at full
        extension (reference: mocks/Circle-to-Line Morph Animation.gif).

        Two pipes approach from both sides: the drop deforms slightly at
        the contact points (necks form, water starts to flow), then the
        deformation freezes and the flow drains the drop — the stream
        extends while the drop shrinks, coupled — until the drop is fully
        drained at full extension and only the stream remains.  The retract
        runs its own variant (``self._retract_w``): the drop stays drained
        while the line is long and re-forms only when the line is close.
        One element, one ink: no overlap, no seam, no second wave.
        """
        prof = self._env.profile(self._anim_t)
        amp = ribbon_amplitudes(prof) * e ** 1.5
        x, centre = ribbon_centre(amp, 2 * math.pi * 0.6 * self._anim_t, extent=e)
        half_w = max((x[-1] - x[0]) / 2.0, 1e-9)
        u = np.linspace(-1.0, 1.0, len(x))
        s = max(BODY_HALF_MIN_PX / d, BODY_HALF_UNITS)
        h = body_profile(e, u, s, half_w, self._retract_w)
        path = QPainterPath()
        path.moveTo(x[0] * d, d / 2 + (centre[0] - h[0]) * d)
        for xi, yi in zip(x[1:], centre[1:] - h[1:]):
            path.lineTo(xi * d, d / 2 + yi * d)
        for xi, yi in zip(x[::-1], (centre + h)[::-1]):
            path.lineTo(xi * d, d / 2 + yi * d)
        path.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_qcolor(rgb, alpha))       # one ink
        p.drawPath(path)

    def _ribbon_path(self, d: float, extent: float) -> QPainterPath:
        """The wave's centre line as a path (for the glow strokes).

        Per-point amplitude: each point shows the intensity of a moment
        ago, the tips furthest back — changes sweep centre -> outward.
        """
        prof = self._env.profile(self._anim_t)
        x, centre = ribbon_centre(ribbon_amplitudes(prof) * extent ** 1.5,
                                  2 * math.pi * 0.6 * self._anim_t, extent=extent)
        path = QPainterPath()
        path.moveTo(x[0] * d, d / 2 + centre[0] * d)
        for xi, yi in zip(x[1:], centre[1:]):
            path.lineTo(xi * d, d / 2 + yi * d)
        return path

    def _paint_ribbon_glow(self, p: QPainter, d: float, rgb, extent: float,
                           alpha: float) -> None:
        """Halo and mid strokes, drawn UNDER the body so the drop hides
        them; they only show around the stream outside the drop."""
        path = self._ribbon_path(d, extent)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for w, a in RIBBON_GLOW_STROKES:
            # constant alpha: the line never fades, it only changes shape
            p.setPen(QPen(_qcolor(rgb, a * alpha), max(1.4, d * w),
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)

    # ---- mouse ----------------------------------------------------------

    def mousePressEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = e.position()
            self._dragging = False
        elif e.button() == Qt.MouseButton.RightButton:
            self.context_requested.emit(e.globalPosition())

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if (self._press_pos is not None and not self._dragging
                and e.buttons() & Qt.MouseButton.LeftButton):
            delta = e.position() - self._press_pos
            if abs(delta.x()) + abs(delta.y()) > DRAG_THRESHOLD_PX:
                self._dragging = True
                self.drag_requested.emit()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self._press_pos = None
            self._dragging = False

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            self.double_clicked.emit()

