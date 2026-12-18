"""Render the per-theme overlap preview sheet (headless).

Each panel: both channels active (her output + the user's mic), so the
theme shows its own speaking layer and its own listening layer together.
"""
import math
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, "Bella/src/ui")

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QPainter, QColor, QFont

from bubble_widget import BubbleWidget
from ripple_themes import THEMES
from ui_settings import UiSettings
from wave_math import VisualMode

app = QApplication([])


def speech(peak):
    return lambda t: peak * (0.5 + 0.5 * math.sin(t * 9.0)) * (0.6 + 0.35 * math.sin(t * 2.3) ** 2)


def render(theme, output_active, mic_active, size=250, seconds=2.2):
    b = BubbleWidget(UiSettings(size=size, theme=theme))
    b.show()
    b._timer.stop()
    b.set_channels(output_active, mic_active, False)
    t = 0.0
    while t < seconds:                  # let layers fade in and voice play
        b._target_intensity = speech(1.0)(t) if output_active else 0.0
        b._advance(1 / 60)
        t += 1 / 60
    img = b.grab().toImage()
    b.close()
    return img


panels = [(key, True, True, f"{THEMES[key].label} - overlap") for key in THEMES]
panels.append(("ribbon", True, False, "ribbon - her alone"))
SIZE = 250
cols = 3
rows = (len(panels) + cols - 1) // cols
sheet = QImage(SIZE * cols, (SIZE + 30) * rows, QImage.Format.Format_ARGB32)
sheet.fill(QColor(24, 26, 38))
p = QPainter(sheet)
for i, (theme, out_a, mic_a, label) in enumerate(panels):
    x, y = (i % cols) * SIZE, (i // cols) * (SIZE + 30)
    p.drawImage(x, y + 30, render(theme, out_a, mic_a, SIZE))
    p.setPen(QColor(223, 226, 240))
    p.setFont(QFont("Sans Serif", 9))
    p.drawText(x + 8, y + 20, label)
p.end()
out = "tasks/ui-rework/mocks/overlap-per-theme-preview.png"
sheet.save(out)
print("saved", out)
