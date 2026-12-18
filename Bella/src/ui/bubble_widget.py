"""The Bella bubble: a dark glass sphere drawn live with QPainter.

The shapes inside the glass come from the selected ripple theme
(:mod:`ripple_themes`); this widget only animates time, feeds the voice and
paints.  The static glass sphere is one cached pixmap, so per frame only a
handful of vector shapes are drawn.
"""
from __future__ import annotations

import math
import time
from typing import Optional, Sequence

import numpy as np

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QWidget

from ripple_themes import Curve, Dot, Glow, Ring, VoiceState, get_theme
from ui_settings import UiSettings
from wave_math import (TURN_SILENCE_SECONDS, EXPAND_BLEND_RATE,
                       RETRACT_BLEND_RATE, EnvelopeHistory, RibbonFader,
                       StateFader, VisualMode, body_profile, retract_rate,
                       ribbon_amplitudes, ribbon_centre, ripple_rings,
                       scale_intensity)

FPS = 30
DRAG_THRESHOLD_PX = 6
GLASS = 0.435            # glass radius as a fraction of the widget diameter
HUE_SWING = 0.08         # speaking colour breathes +-8 % of the hue wheel around rose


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
        self._mode = VisualMode.IDLE
        self._fader = StateFader()
        self._voice = VoiceState()
        self._theme = get_theme(settings.theme)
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


# ==========================================================================
# Preserved from ribbon-work (DORMANT — not wired into the live app).
# The one-body drop/stream widget: turn-hold speaking line, envelope
# history, ploop retract, horizontal stretch.  Integration as a selectable
# theme is deferred; the class is fully functional standalone.
# ==========================================================================
FPS = 30
DRAG_THRESHOLD_PX = 6

# The ribbon's neon: stacked glow strokes (width in diameter units, alpha)
# around the one body.  The body itself is a single filled outline (the
# drop <-> stream morph); its stream thickness matches the old core stroke.
RIBBON_GLOW_STROKES = ((0.016, 0.16), (0.009, 0.40))
BODY_HALF_MIN_PX = 0.7       # stream half-thickness floor, px
BODY_HALF_UNITS = 0.002      # stream half-thickness, diameter units

# Speaking extent: the wave grows out of the centre point when the voice
# starts and then HOLDS for the whole turn — pauses only flatten the wave
# (loudness shapes the amplitude, not the length).  The line contracts only
# when the turn ends: a silence longer than TURN_SILENCE_SECONDS, or the
# mode leaving speaking (the fader's morph contracts it either way).
# Intensity at or below EXTENT_FLOOR counts as silence.
EXTENT_FLOOR = 0.08
EXTEND_RATE = 20.0     # per second, exponential attack (snappy)
RETRACT_RATE = 4.0     # reach units per second at full retract speed; inside
                       # the ploop zone (retract_rate) it drops to a constant
                       # slow rate so the circle's re-form stays visible




class RibbonBubbleWidget(QWidget):
    """Animated bubble. Feed it ``set_intensity`` and ``set_mode``."""

    drag_requested = Signal()
    double_clicked = Signal()
    context_requested = Signal(QPointF)  # global position

    def __init__(self, settings: UiSettings, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._settings = settings
        self._target_intensity = 0.0
        self._intensity = 0.0
        self._env = EnvelopeHistory()
        self._audio_extent = 1.0     # speaking: voice-driven reach of the wave
        self._turn_active = False    # the line holds while a turn is live
        self._silence_t = 0.0        # silence accumulated within the turn
        self._extent_level = 0.0     # fast-release follower of the voice, for the reach
        self._mode = VisualMode.IDLE
        self._fader = RibbonFader()
        self._prev_e_eff = 0.0     # last frame's visual extent, for direction
        self._retract_w = 0.0      # 0 = expand drop profile, 1 = retract profile
        self._hue = 0.0
        self._anim_t = 0.0          # seconds of animation time (drives the wave phase)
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

    # ---- public API -----------------------------------------------------

    def apply_settings(self, settings: UiSettings) -> None:
        self._settings = settings
        self.setFixedSize(settings.size, settings.size)
        self._cache = None
        self.update()

    def set_intensity(self, raw: float) -> None:
        """Raw 0..1 intensity from the audio processor."""
        self._target_intensity = scale_intensity(raw, self._settings.sensitivity)

    def set_mode(self, mode: VisualMode) -> None:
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
        self._anim_t += dt
        self._fader.update(dt, self._mode)
        self._hue = (self._hue + self._settings.hue_speed * dt) % 1.0
        # fast attack, slower release: voice-following without jitter
        rate = 18.0 if self._target_intensity > self._intensity else 7.0
        self._intensity += (self._target_intensity - self._intensity) * min(1.0, dt * rate)
        # the ribbon samples this history per point (centre first, tips last)
        self._env.push(self._anim_t, self._intensity)
        # speaking: the wave reaches out from the centre point when the voice
        # starts, then HOLDS for the whole turn; other modes leave the
        # fader's choreography untouched.  The reach follows the voice
        # through its own fast-release follower (the amplitude's slower
        # release would leave short inputs stuck mid-morph).
        lrate = 18.0 if self._target_intensity > self._extent_level else 25.0
        self._extent_level += ((self._target_intensity - self._extent_level)
                               * min(1.0, dt * lrate))
        if self._mode is VisualMode.SPEAKING:
            # the line is the turn: onset expands it, pauses only flatten
            # the wave (amplitude follows the voice), and only a long
            # silence ends the turn and lets the line contract
            if self._extent_level > EXTENT_FLOOR:
                self._turn_active = True
                self._silence_t = 0.0
            elif self._turn_active:
                self._silence_t += dt
                if self._silence_t >= TURN_SILENCE_SECONDS:
                    self._turn_active = False
            target = 1.0 if self._turn_active else 0.0
        else:
            self._turn_active = False
            self._silence_t = 0.0
            target = 1.0
        # extend: exponential attack; retract: full-speed slew, then the
        # ploop zone — a constant slow rate so the tube->circle re-form shows
        if target > self._audio_extent:
            self._audio_extent += ((target - self._audio_extent)
                                   * min(1.0, dt * EXTEND_RATE))
        else:
            self._audio_extent = max(target, self._audio_extent - dt * retract_rate(
                self._audio_extent, RETRACT_RATE))
        # body shape direction: the retract has its own drop profile (the
        # circle re-forms only when the line is close).  Fast toward the
        # retract profile (the drop stays drained while the line is long),
        # gentle toward the expand profile (a mid-morph reversal
        # crossfades instead of popping)
        e_now = self._fader.ribbon_extent * self._audio_extent
        falling = e_now < self._prev_e_eff - 1e-3
        rate = RETRACT_BLEND_RATE if falling else EXPAND_BLEND_RATE
        self._retract_w += ((1.0 if falling else 0.0) - self._retract_w) \
            * min(1.0, dt * rate)
        self._prev_e_eff = e_now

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
        main, end = f.colors(self._hue, s.saturation, s.wave_offset)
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
        clip.addEllipse(c, d * 0.435, d * 0.435)
        p.setClipPath(clip)
        e, k = f.ribbon_extent, f.ring_scale
        e_eff = e * self._audio_extent   # the voice scales the reach in speaking
        if k > 0.001:
            self._paint_rings(p, d, main, k)
        if e_eff > 0.001:
            # glow first, then the one body over it in the same ink: the
            # body is a single outline, so there is no overlap and no seam
            self._paint_ribbon_glow(p, d, main, e_eff)
        self._paint_body(p, d, main, e_eff)
        p.setClipping(False)

        # ring
        grad = QLinearGradient(0, 0, d, d)
        grad.setColorAt(0.0, _qcolor(main, 0.95))
        grad.setColorAt(1.0, _qcolor(end, 0.95))
        pen = QPen(QBrush(grad), max(1.5, d * 0.0125))
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(c, d * 0.46, d * 0.46)
        p.end()

    def _paint_body(self, p: QPainter, d: float, rgb, e: float) -> None:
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
        p.setBrush(_qcolor(rgb))       # opaque, one ink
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

    def _paint_ribbon_glow(self, p: QPainter, d: float, rgb, extent: float) -> None:
        """Halo and mid strokes, drawn UNDER the body so the drop hides
        them; they only show around the stream outside the drop."""
        path = self._ribbon_path(d, extent)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for w, a in RIBBON_GLOW_STROKES:
            # constant alpha: the line never fades, it only changes shape
            p.setPen(QPen(_qcolor(rgb, a), max(1.4, d * w),
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPath(path)

    def _paint_rings(self, p: QPainter, d: float, rgb, scale: float) -> None:
        """Concentric rings; ``scale`` < 1 draws them gathered toward the centre."""
        f = self._fader
        c = QPointF(d / 2, d / 2)
        glass_r = d * 0.435
        p.setBrush(Qt.BrushStyle.NoBrush)
        for ring in ripple_rings(f.phase, f.flow):
            pen = QPen(_qcolor(rgb, ring.alpha), ring.width * d * (0.4 + 0.6 * scale))
            p.setPen(pen)
            r = ring.radius * glass_r * scale
            p.drawEllipse(c, r, r)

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
