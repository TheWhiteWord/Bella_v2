"""Render the user-overlay preview sheet (headless)."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, "Bella/src/ui")

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage, QPainter, QColor, QFont
from PySide6.QtCore import Qt

from bubble_widget import BubbleWidget
from ui_settings import UiSettings
from wave_math import VisualMode

app = QApplication([])


def speech(peak):
    import math
    return lambda t: peak * (0.5 + 0.5 * math.sin(t * 9.0)) * (0.6 + 0.35 * math.sin(t * 2.3) ** 2)


def render(theme, user_level, size=250):
    b = BubbleWidget(UiSettings(size=size, theme=theme))
    b.show()
    b._timer.stop()
    b.set_mode(VisualMode.SPEAKING)
    t = 0.0
    while t < 1.2:                      # let her line fully expand
        b._target_intensity = speech(1.0)(t)
        b._advance(1 / 60)
        t += 1 / 60
    b.set_user_intensity(user_level)
    t = 0.0
    while t < 0.8:                      # let the overlay fade in
        b._target_intensity = speech(1.0)(t + 1.2)
        b._advance(1 / 60)
        t += 1 / 60
    img = b.grab().toImage()
    b.close()
    return img


panels = [
    ("ribbon", 0.0, "ribbon - her alone"),
    ("ribbon", 0.4, "ribbon - user at 0.4"),
    ("ribbon", 0.8, "ribbon - user at 0.8"),
    ("stone_drops", 0.8, "stone_drops - user at 0.8"),
]
SIZE = 250
sheet = QImage(SIZE * len(panels), SIZE + 30, QImage.Format.Format_ARGB32)
sheet.fill(QColor(24, 26, 38))
p = QPainter(sheet)
for i, (theme, level, label) in enumerate(panels):
    img = render(theme, level, SIZE)
    p.drawImage(i * SIZE, 30, img)
    p.setPen(QColor(223, 226, 240))
    p.setFont(QFont("Sans Serif", 9))
    p.drawText(i * SIZE + 8, 20, label)
p.end()
out = "tasks/ui-rework/mocks/user-overlay-preview.png"
sheet.save(out)
print("saved", out)
