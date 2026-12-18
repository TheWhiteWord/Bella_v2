"""Offscreen strip: ribbon hold behavior — onset, voice, long silence (held),
mode leave (retract)."""
import math
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, "Bella/src/ui")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter
from PySide6.QtWidgets import QApplication

from bubble_widget import BubbleWidget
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


def main():
    app = QApplication([])
    b = BubbleWidget(UiSettings(size=SIZE, theme="ribbon"))
    b.show()
    b._timer.stop()
    b.set_mode(VisualMode.SPEAKING)

    stages = []
    # 1: voice onset, mid-expand
    drive(b, 0.15, speech(0.9))
    stages.append(("onset 0.15s", b.grab().toImage()))
    # 2: speaking with voice, full line
    drive(b, 1.0, speech(0.9))
    stages.append(("speaking", b.grab().toImage()))
    # 3: LONG silence mid-turn — the line must HOLD (flattened), not retract
    drive(b, 4.0, lambda t: 0.0)
    stages.append(("silence 4s (held)", b.grab().toImage()))
    assert b._audio_extent > 0.9, f"line dropped during silence: {b._audio_extent}"
    # 4: voice returns — still the same held line, waving again
    drive(b, 0.8, speech(0.9))
    stages.append(("voice returns", b.grab().toImage()))
    # 5: engine leaves SPEAKING but her voice keeps sounding (delivery is
    # registered at the player pipe, before the speakers finish) — held
    b.set_mode(VisualMode.IDLE)
    drive(b, 1.0, speech(0.9))
    stages.append(("mode left, voice on", b.grab().toImage()))
    assert b._audio_extent > 0.9, f"line dropped while voice sounding: {b._audio_extent}"
    # 6: sound stops — folds after the 0.5 s hold
    drive(b, 0.7, lambda t: 0.0)
    stages.append(("sound stops", b.grab().toImage()))
    # 7: retracted
    drive(b, 1.0, lambda t: 0.0)
    stages.append(("retracted", b.grab().toImage()))
    assert b._audio_extent < 0.01, f"did not retract: {b._audio_extent}"
    b.close()

    W = len(stages) * CELL + 10
    H = CELL + LABEL_H + 10
    sheet = QImage(W, H, QImage.Format.Format_RGBA8888)
    sheet.fill(QColor("#101018"))
    p = QPainter(sheet)
    p.setFont(QFont("sans-serif", 9))
    for i, (label, img) in enumerate(stages):
        x = 5 + i * CELL
        p.setPen(QColor("#8a90a6"))
        p.drawText(x, 4, CELL, LABEL_H, Qt.AlignmentFlag.AlignCenter, label)
        p.drawImage(x + 8, LABEL_H + 4, img.convertToFormat(QImage.Format.Format_RGBA8888))
    p.end()
    out = "tasks/ui-rework/mocks/ribbon-hold-strip.png"
    sheet.save(out)
    print("saved", out)


main()
