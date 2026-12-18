"""Offscreen contact sheet: 5 themes x modes (LOADING / LISTENING / SPEAKING / rest)."""
import math
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, "Bella/src/ui")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication

from bubble_widget import BubbleWidget
from ripple_themes import THEMES
from ui_settings import UiSettings
from wave_math import VisualMode

SIZE = 200
CELL = SIZE + 16
LABEL_H = 22


def speech(peak):
    return lambda t: peak * (0.5 + 0.5 * math.sin(t * 9.0)) * (0.6 + 0.35 * math.sin(t * 2.3) ** 2)


def drive(b, seconds, level_fn=None, dt=1 / 60):
    t = 0.0
    while t < seconds:
        if level_fn:
            b._target_intensity = level_fn(t)
        b._advance(dt)
        t += dt


def shot(theme, mode, peak=0.0, seconds=2.6):
    b = BubbleWidget(UiSettings(size=SIZE, theme=theme))
    b.show()
    b._timer.stop()
    b.set_mode(mode)
    drive(b, seconds, speech(peak) if mode is VisualMode.SPEAKING else None)
    img = b.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    b.close()
    return img


def main():
    app = QApplication([])
    modes = [(VisualMode.LOADING, "LOADING", 0.0),
             (VisualMode.LISTENING, "LISTENING", 0.0),
             (VisualMode.SPEAKING, "SPEAKING (voice)", 0.9),
             (VisualMode.IDLE, "rest", 0.0)]
    themes = list(THEMES)
    cols = len(modes)
    rows = len(themes) + 1  # + ribbon morph stages row

    W = cols * CELL + 120
    H = rows * (CELL + LABEL_H) + 10
    sheet = QImage(W, H, QImage.Format.Format_RGBA8888)
    sheet.fill(QColor("#101018"))
    p = QPainter(sheet)
    p.setFont(QFont("sans-serif", 9))

    # header row: mode names
    for c, (_, label, _) in enumerate(modes):
        p.setPen(QColor("#8a90a6"))
        p.drawText(120 + c * CELL, 14, CELL, LABEL_H, Qt.AlignmentFlag.AlignCenter, label)

    for r, key in enumerate(themes):
        y = 20 + r * (CELL + LABEL_H)
        p.setPen(QColor("#dfe2f0"))
        p.drawText(4, y + CELL // 2, 110, 20, Qt.AlignmentFlag.AlignLeft, THEMES[key].label)
        for c, (mode, _, peak) in enumerate(modes):
            img = shot(key, mode, peak)
            p.drawImage(120 + c * CELL + 8, y + LABEL_H - 8, img)

    # ribbon morph stages: expand mid-flight and full line
    y = 20 + len(themes) * (CELL + LABEL_H)
    p.setPen(QColor("#dfe2f0"))
    p.drawText(4, y + CELL // 2, 110, 20, Qt.AlignmentFlag.AlignLeft, "Ribbon morph")
    stages = [("onset 0.10s", 0.10), ("onset 0.25s", 0.25), ("full turn", 1.2)]
    for c, (label, secs) in enumerate(stages):
        b = BubbleWidget(UiSettings(size=SIZE, theme="ribbon"))
        b.show()
        b._timer.stop()
        b.set_mode(VisualMode.SPEAKING)
        drive(b, secs, speech(0.9))
        img = b.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        b.close()
        p.setPen(QColor("#8a90a6"))
        p.drawText(120 + c * CELL, y + 4, CELL, LABEL_H, Qt.AlignmentFlag.AlignCenter, label)
        p.drawImage(120 + c * CELL + 8, y + LABEL_H + 4, img)

    p.end()
    out = "tasks/ui-rework/mocks/modes-themes-contact-sheet.png"
    sheet.save(out)
    print("saved", out, sheet.width(), "x", sheet.height())


main()
