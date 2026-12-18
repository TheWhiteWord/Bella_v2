"""The Bella bubble: a dark glass sphere drawn live with QPainter.

Replaces the old pre-rendered PNG frame matrix + per-frame PIL pipeline.
Per frame the widget only blits one cached pixmap (the static glass sphere)
and strokes/fills a handful of vector paths; nothing is rescaled.
"""
from __future__ import annotations

import math
import time
from typing import Optional

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QWidget

from ui_settings import UiSettings
from wave_math import (DOT_HALF, EnvelopeHistory, StateFader, VisualMode,
                       ribbon_amplitudes, ribbon_edges, ribbon_half_thickness,
                       ripple_rings, scale_intensity)

FPS = 30
DRAG_THRESHOLD_PX = 6


def _qcolor(rgb, alpha: float = 1.0) -> QColor:
    c = QColor(*rgb)
    c.setAlphaF(min(max(alpha, 0.0), 1.0))
    return c


class BubbleWidget(QWidget):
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
        self._mode = VisualMode.IDLE
        self._fader = StateFader()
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
        if e > 0.001:
            self._paint_ribbon(p, d, main, e)
        if k > 0.001:
            self._paint_rings(p, d, main, k)
        if e < 0.999:   # the point every transition passes through
            core = _qcolor(main, 0.9 * (1.0 - e))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(core)
            p.drawEllipse(c, d * DOT_HALF, d * DOT_HALF)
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

    def _paint_ribbon(self, p: QPainter, d: float, rgb, extent: float) -> None:
        # per-point amplitude: each point shows the intensity of a moment
        # ago, the tips furthest back — changes sweep centre -> outward
        prof = self._env.profile(self._anim_t)
        x, up, lo = ribbon_edges(ribbon_amplitudes(prof) * extent ** 1.5,
                                 2 * math.pi * 0.6 * self._anim_t,
                                 ribbon_half_thickness(self._intensity), extent=extent)
        path = QPainterPath()
        path.moveTo(x[0] * d, d / 2 + up[0] * d)
        for xi, yi in zip(x[1:], up[1:]):
            path.lineTo(xi * d, d / 2 + yi * d)
        for xi, yi in zip(x[::-1], lo[::-1]):
            path.lineTo(xi * d, d / 2 + yi * d)
        path.closeSubpath()
        # cheap glow: a wide translucent stroke under the solid fill
        p.setPen(QPen(_qcolor(rgb, 0.28 * extent), d * 0.03, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_qcolor(rgb))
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
