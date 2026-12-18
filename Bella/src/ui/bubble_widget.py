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

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QPolygonF, QRadialGradient)
from PySide6.QtWidgets import QWidget

from ripple_themes import Curve, Dot, Glow, Ring, VoiceState, get_theme
from ui_settings import UiSettings
from wave_math import StateFader, VisualMode, scale_intensity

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
