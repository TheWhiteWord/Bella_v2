#!/usr/bin/env python3
"""Preview the bubble without the engine: ``make ui-demo``.

Cycles Listening -> Thinking -> Speaking with a synthetic voice, so you can
see the crossfades and the ripples of every theme (switch themes in the panel
or the right-click menu) and try the panel and menu.
Settings you change here are saved like in the real app (BELLA_UI_SETTINGS
points elsewhere if you want a scratch copy).
"""
import math
import random
import sys
import time

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from voice_visualizer import VoiceVisualizerWindow
from wave_math import VisualMode

SEQUENCE = [(VisualMode.LISTENING, 4.0), (VisualMode.THINKING, 3.5), (VisualMode.SPEAKING, 7.0)]


def main() -> int:
    app = QApplication(sys.argv)
    win = VoiceVisualizerWindow(trace=False, load_catalog=True)
    win.show()
    state = {"i": -1, "until": 0.0, "level": 0.0}

    def tick():
        now = time.monotonic()
        if now >= state["until"]:
            state["i"] = (state["i"] + 1) % len(SEQUENCE)
            mode, length = SEQUENCE[state["i"]]
            state["until"] = now + length
            win.set_mode(mode)
        if win.mode is VisualMode.SPEAKING:
            syllable = 0.5 + 0.5 * math.sin(now * 9.0)          # word-like pulsing
            target = max(0.0, syllable * (0.55 + 0.4 * random.random()))
            state["level"] += (target - state["level"]) * 0.35
        else:
            state["level"] *= 0.8
        win.set_voice_intensity(state["level"])
        # synthetic pitch bands (the real app gets these from the audio analysis)
        win.set_voice_bands([state["level"] * (0.45 + 0.55 * math.sin(now * (3 + i) + i) ** 2)
                             for i in range(6)])

    timer = QTimer()
    timer.setInterval(30)
    timer.timeout.connect(tick)
    timer.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
