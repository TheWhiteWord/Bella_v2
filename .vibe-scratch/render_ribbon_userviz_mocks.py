"""Mock candidates for the ribbon theme's USER-channel visual.

Renders the real bubble (her wave / rest drop) and paints candidate
user-channel visuals on top, in teal, so they can be judged side by side.
Rows: current look + 5 candidates. Columns: you-only, overlap frame A,
overlap frame B (two phases so motion direction is visible).
"""
import math
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, "Bella/src/ui")

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QPainter, QColor, QFont, QPen, QBrush, QRadialGradient
from PySide6.QtCore import QPointF, Qt

from bubble_widget import BubbleWidget
from ui_settings import UiSettings
from wave_math import (VisualMode, ribbon_amplitudes, ribbon_centre)

app = QApplication([])
D = 250
TEAL = (94, 224, 208)


def speech(peak):
    return lambda t: peak * (0.5 + 0.5 * math.sin(t * 9.0)) * (0.6 + 0.35 * math.sin(t * 2.3) ** 2)


def drive(b, seconds, fn=None):
    t = 0.0
    while t < seconds:
        if fn:
            b._target_intensity = fn(t)
        b._advance(1 / 60)
        t += 1 / 60


def curve_px(b):
    """The exact wave curve the bubble is painting, in pixels."""
    prof = b._env.profile(b._anim_t)
    amp = ribbon_amplitudes(prof) * b._audio_extent ** 1.5
    x, centre = ribbon_centre(amp, 2 * math.pi * 0.6 * b._anim_t,
                             extent=b._audio_extent)
    xs = [float(v) * D for v in x]
    ys = [D / 2 + float(v) * D for v in centre]
    return xs, ys


def make_base(her_active, extra=0.0):
    """Her channel only (no theme listening layer) + optional extra drive."""
    b = BubbleWidget(UiSettings(size=D, theme="ribbon", hue_speed=0.0))
    b.show()
    b._timer.stop()
    b.set_channels(her_active, False, False)
    if her_active:
        drive(b, 1.5, speech(1.0))
        if extra:
            drive(b, extra, lambda t: speech(1.0)(t + 1.5))
    img = b.grab().toImage().copy()
    curve = curve_px(b) if her_active else None
    b.close()
    return img, curve


# ---- candidate painters ---------------------------------------------------

def _pen(p, alpha, width=1.6):
    c = QColor(*TEAL)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    p.setPen(QPen(c, width))
    p.setBrush(Qt.BrushStyle.NoBrush)


def _dot(p, x, y, r, alpha):
    c = QColor(*TEAL)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(c))
    p.drawEllipse(QPointF(x, y), r, r)


def _ring(p, x, y, r, alpha, width=1.6):
    _pen(p, alpha, width)
    p.drawEllipse(QPointF(x, y), r, r)


def cand_ripples(p, xs, ys, level, phase, user_only):
    """Small rings sliding ALONG the line toward the centre (direction =
    motion inward = 'receiving')."""
    n = len(xs) if xs else 0
    for k in range(3):
        frac = (phase + k / 3.0) % 1.0
        dist = 1.0 - frac                     # 1 = ends, 0 = centre
        alpha = math.sin(math.pi * frac) * 0.85 * level
        if user_only:
            for sign in (-1, 1):
                _ring(p, D / 2 + sign * dist * D * 0.40, D / 2, 5, alpha)
        else:
            i = int(dist * (n // 2 - 1))
            for idx in (i, n - 1 - i):
                _ring(p, xs[idx], ys[idx], 5, alpha)


def cand_plops(p, xs, ys, level, phase, user_only):
    """Filled dots (stone-drop language in 1D) travelling inward, with a
    short fading trail."""
    n = len(xs) if xs else 0
    for k in range(3):
        frac = (phase + k / 3.0) % 1.0
        for trail, a_mul in ((0.0, 1.0), (0.06, 0.45), (0.12, 0.18)):
            f = (frac - trail) % 1.0
            dist = 1.0 - f
            alpha = math.sin(math.pi * f) * 0.9 * level * a_mul
            if user_only:
                for sign in (-1, 1):
                    _dot(p, D / 2 + sign * dist * D * 0.40, D / 2, 2.6, alpha)
            else:
                i = int(dist * (n // 2 - 1))
                for idx in (i, n - 1 - i):
                    _dot(p, xs[idx], ys[idx], 2.6, alpha)


def cand_knot(p, xs, ys, level, phase, user_only):
    """A teal knot swelling at the line's centre (the drop partially
    re-forming mid-line), pulsing with the user's level."""
    pulse = 0.5 + 0.5 * math.sin(phase * 2 * math.pi * 2.0)
    r = 3 + (6 + 8 * level) * (0.6 + 0.4 * pulse)
    cx, cy = (D / 2, D / 2) if user_only else (xs[len(xs) // 2], ys[len(ys) // 2])
    _dot(p, cx, cy, r, 0.30 + 0.35 * level)
    _ring(p, cx, cy, r + 4, 0.35 * level)


def cand_vertical(p, xs, ys, level, phase, user_only):
    """A vertical counter-wave through the centre — orientation says whose
    channel it is; its phase travels downward."""
    amp = (10 + 14 * level)
    pts = []
    for y in range(int(D * 0.18), int(D * 0.82), 3):
        x = D / 2 + amp * math.sin(2 * math.pi * (y / D * 2.2 - phase))
        pts.append(QPointF(x, y))
    _pen(p, 0.85 * level, 2.0)
    p.drawPolyline(pts)


def cand_glow(p, xs, ys, level, phase, user_only):
    """A teal glow swelling under the line's centre with the user's level."""
    cx, cy = (D / 2, D / 2) if user_only else (xs[len(xs) // 2], ys[len(ys) // 2])
    r = 22 + 30 * level
    g = QRadialGradient(QPointF(cx, cy), r)
    c = QColor(*TEAL)
    c.setAlphaF(0.38 * level)
    g.setColorAt(0.0, c)
    c2 = QColor(*TEAL)
    c2.setAlphaF(0.0)
    g.setColorAt(1.0, c2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(cx, cy), r, r)


CANDIDATES = [
    ("1 ripples along line (inward motion)", cand_ripples),
    ("2 plops travelling inward", cand_plops),
    ("3 centre knot pulsing", cand_knot),
    ("4 vertical counter-wave", cand_vertical),
    ("5 teal glow swell", cand_glow),
]


def render_panel(img, curve, fn, level, phase, user_only):
    from PySide6.QtGui import QPainterPath
    out = img.copy()
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addEllipse(QPointF(D / 2, D / 2), D * 0.435, D * 0.435)
    p.setClipPath(path)
    fn(p, curve[0] if curve else None, curve[1] if curve else None,
       level, phase, user_only)
    p.end()
    return out


# ---- build the sheet ------------------------------------------------------

LEVEL = 0.85
rows = []

# row 0: the CURRENT look (theme listening layer + her wave) for contrast
b = BubbleWidget(UiSettings(size=D, theme="ribbon", hue_speed=0.0))
b.show(); b._timer.stop()
b.set_channels(False, True, False)     # you only, current listening look
drive(b, 0.8)
cur_user = b.grab().toImage().copy()
b.set_channels(True, True, False)      # overlap, current messy look
drive(b, 1.5, speech(1.0))
cur_over_a = b.grab().toImage().copy()
drive(b, 0.35, lambda t: speech(1.0)(t + 1.5))
cur_over_b = b.grab().toImage().copy()
b.close()
rows.append(("CURRENT (stone rings + wave)", [cur_user, cur_over_a, cur_over_b]))

for name, fn in CANDIDATES:
    user_img, _ = make_base(her_active=False)
    over_a, curve_a = make_base(her_active=True)
    over_b, curve_b = make_base(her_active=True, extra=0.35)
    panels = [
        render_panel(user_img, None, fn, LEVEL, 0.15, user_only=True),
        render_panel(over_a, curve_a, fn, LEVEL, 0.15, user_only=False),
        render_panel(over_b, curve_b, fn, LEVEL, 0.50, user_only=False),
    ]
    rows.append((name, panels))

COLS = 3
LABEL_H = 26
sheet = QImage(D * COLS, (D + LABEL_H) * len(rows), QImage.Format.Format_ARGB32)
sheet.fill(QColor(24, 26, 38))
p = QPainter(sheet)
p.setFont(QFont("Sans Serif", 9))
for r, (name, panels) in enumerate(rows):
    y = r * (D + LABEL_H)
    p.setPen(QColor(223, 226, 240))
    p.drawText(8, y + 17, name)
    for c, img in enumerate(panels):
        p.drawImage(c * D, y + LABEL_H, img)
    if r == 0:
        for c, txt in enumerate(["you only", "overlap A", "overlap B"]):
            p.setPen(QColor(140, 144, 166))
            p.drawText(c * D + D - 70, y + 17, txt)
p.end()
out = "tasks/ui-rework/mocks/ribbon-userviz-candidates.png"
sheet.save(out)
print("saved", out)
