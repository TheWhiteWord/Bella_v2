# Preserved from ribbon-work (DORMANT bench): the mic-driven assessment bench
# (mode keys 1/2/0, auto-cycle, mic input).  Runs against the live window;
# the ribbon theme itself is not wired in yet.  Integration deferred.

#!/usr/bin/env python3
"""Assessment bench for the visualizer: ``make ui-demo``.

Runs the REAL window (bubble, slide-out panel, menu, pickers) so every
panel control can be exercised exactly as shipped, plus a control strip:

* Mode buttons: Listening, Speaking, Idle (speaking kept between the
  other two, so every transition can be watched).  Keys:
  1 listening, 2 speaking, 0 idle.
* ``Auto-cycle`` walks Listening -> Speaking -> Idle -> Speaking so
  all four transitions play hands-free.
* ``Mic`` feeds your microphone into the ribbon while speaking (you mock
  Bella's voice yourself).  The mic NEVER changes the mode — modes are
  manual here; without it, speaking falls back to a synthetic voice.

``BELLA_DEMO_SOURCE`` picks a specific PulseAudio source (the default
source is used otherwise).  Settings persist like the real app; point
``BELLA_UI_SETTINGS`` elsewhere for a scratch copy.
"""
import math
import os
import subprocess
import sys
import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QHBoxLayout,
                               QLabel, QPushButton, QVBoxLayout, QWidget)

from audio_processor import AudioProcessor
from system_audio_listener import SystemAudioListener
from voice_visualizer import VoiceVisualizerWindow
from wave_math import VisualMode

TICK_MS = 30
# speaking sits between the other two, so the cycle shows every transition
AUTO_SEQUENCE = [(VisualMode.LISTENING, 3.0), (VisualMode.SPEAKING, 5.0),
                 (VisualMode.IDLE, 3.0), (VisualMode.SPEAKING, 5.0)]

CONTROLS_QSS = """
QWidget { background: #181a26; color: #dfe2f0; font-size: 12px; }
QPushButton { background: #232635; border: 1px solid rgba(255,255,255,0.10);
  border-radius: 8px; padding: 6px 14px; }
QPushButton:hover { border-color: #8aa4ff; }
QPushButton:checked { background: #ff5d73; color: #14151f; font-weight: bold; }
QCheckBox { spacing: 6px; }
QCheckBox::indicator { width: 14px; height: 14px; border-radius: 4px;
  background: #232635; border: 1px solid rgba(255,255,255,0.10); }
QCheckBox::indicator:checked { background: #ff5d73; }
QCheckBox:disabled { color: #8a90a6; }
QLabel { color: #8a90a6; }
"""


def detect_mic_source(log=print):
    """A PulseAudio source that is a microphone (not a .monitor), or None.

    ``BELLA_DEMO_SOURCE`` wins if set (anything but ``auto``); then the
    default source, then the first non-monitor source found.
    """
    explicit = os.environ.get("BELLA_DEMO_SOURCE")
    if explicit and explicit != "auto":
        return explicit
    try:
        src = subprocess.check_output(
            ["pactl", "get-default-source"], timeout=5).decode().strip()
        if src and ".monitor" not in src:
            return src
        sources = subprocess.check_output(
            ["pactl", "list", "short", "sources"], timeout=5).decode()
        for line in sources.splitlines():
            parts = line.split()
            if len(parts) >= 2 and ".monitor" not in parts[1]:
                return parts[1]
    except (OSError, subprocess.SubprocessError) as e:
        log(f"[demo] mic detection: {e}")
    return None


def syllable_target(now: float) -> float:
    """Deterministic word-like envelope in 0..1 (the synthetic voice)."""
    syllable = max(0.0, math.sin(now * 9.0))
    stress = 0.55 + 0.45 * (0.5 + 0.5 * math.sin(now * 1.7))
    return min(1.0, syllable * stress)


class DemoControls(QWidget):
    """Mode strip next to the bubble. Emits; never touches the window."""

    mode_selected = Signal(object)   # VisualMode
    auto_toggled = Signal(bool)
    mic_toggled = Signal(bool)

    # speaking stays between the other two; idle trails at the end
    ORDER = [VisualMode.LISTENING, VisualMode.SPEAKING, VisualMode.IDLE]
    LABELS = {VisualMode.LISTENING: "Listening", VisualMode.SPEAKING: "Speaking",
              VisualMode.IDLE: "Idle"}
    KEYS = {Qt.Key.Key_1: VisualMode.LISTENING, Qt.Key.Key_2: VisualMode.SPEAKING,
            Qt.Key.Key_0: VisualMode.IDLE}

    def __init__(self, mic_source=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bella demo")
        self.setStyleSheet(CONTROLS_QSS)
        self._buttons = []
        row = QHBoxLayout()
        for mode in self.ORDER:
            b = QPushButton(self.LABELS[mode])
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, m=mode: self.select(m))
            row.addWidget(b)
            self._buttons.append((mode, b))
        top = QWidget()
        top.setLayout(row)

        self._auto = QCheckBox("Auto-cycle")
        self._auto.toggled.connect(self.auto_toggled)
        self._mic = QCheckBox("Mic")
        self._mic.setEnabled(mic_source is not None)
        self._mic.setChecked(mic_source is not None)
        self._mic.toggled.connect(self.mic_toggled)
        self._note = QLabel(mic_source or "no mic found - synthetic voice")
        self._note.setMinimumWidth(160)
        bottom = QHBoxLayout()
        bottom.addWidget(self._auto)
        bottom.addWidget(self._mic)
        bottom.addWidget(self._note, 1)
        low = QWidget()
        low.setLayout(bottom)

        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        v.addWidget(top)
        v.addWidget(low)
        v.addWidget(QLabel("keys: 1 listening - 2 speaking - 0 idle - a auto - m mic"))
        self.set_mode(VisualMode.LISTENING)

    # ---- API used by main() and the tests --------------------------------

    def buttons(self):
        """``[(mode, button), ...]`` in display order."""
        return list(self._buttons)

    def select(self, mode: VisualMode) -> None:
        self._auto.blockSignals(True)
        self._auto.setChecked(False)          # a manual pick stops the cycle
        self._auto.blockSignals(False)
        self.set_mode(mode)
        self.mode_selected.emit(mode)

    def set_mode(self, mode: VisualMode) -> None:
        for m, b in self._buttons:
            b.setChecked(m is mode)

    def set_auto(self, on: bool) -> None:
        self._auto.setChecked(on)

    def auto_on(self) -> bool:
        return self._auto.isChecked()

    def set_mic(self, on: bool) -> None:
        if self._mic.isEnabled():
            self._mic.setChecked(on)

    def set_mic_note(self, text: str) -> None:
        self._note.setText(text)

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in self.KEYS:
            self.select(self.KEYS[e.key()])
        elif e.key() == Qt.Key.Key_A:
            self._auto.toggle()
        elif e.key() == Qt.Key.Key_M:
            if self._mic.isEnabled():
                self._mic.toggle()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e) -> None:  # noqa: N802
        QApplication.quit()


class MicInput:
    """Mic -> AudioProcessor. Feeds intensity only; never changes the mode."""

    def __init__(self, source, on_intensity):
        self.source = source
        self.processor = AudioProcessor(smoothing_factor=0.3,
                                        update_interval_ms=TICK_MS)
        self.processor.intensity_updated.connect(on_intensity)
        self.listener = SystemAudioListener(source, callback=self.processor.add_audio_chunk)
        self.running = False

    def start(self) -> None:
        if self.running:
            return
        self.listener.start()
        self.processor.start()
        self.running = True

    def stop(self) -> None:
        if not self.running:
            return
        self.processor.stop()
        self.listener.stop()
        self.running = False

    @property
    def alive(self) -> bool:
        return (self.running and self.listener.thread is not None
                and self.listener.thread.is_alive())


def main() -> int:
    app = QApplication(sys.argv)
    win = VoiceVisualizerWindow(trace=False, load_catalog=True)
    win.show()

    source = detect_mic_source()
    controls = DemoControls(mic_source=source)
    controls.show()
    mic = MicInput(source, win.set_voice_intensity) if source else None
    if mic:
        mic.start()

    state = {"i": 0, "until": 0.0, "level": 0.0, "mic_lost": False}

    def set_mode(mode: VisualMode) -> None:
        win.set_mode(mode)
        controls.set_mode(mode)
    set_mode(VisualMode.LISTENING)

    def mic_active() -> bool:
        return mic is not None and mic.alive

    def tick():
        now = time.monotonic()
        if mic and mic.running and not mic.alive and not state["mic_lost"]:
            state["mic_lost"] = True
            controls.set_mic_note("mic lost - synthetic voice")
        if controls.auto_on() and now >= state["until"]:
            state["i"] = (state["i"] + 1) % len(AUTO_SEQUENCE)
            mode, length = AUTO_SEQUENCE[state["i"]]
            state["until"] = now + length
            controls.set_mode(mode)
            win.set_mode(mode)
        # the ribbon follows the mic while speaking; otherwise a synthetic
        # voice plays, so the wave can be judged without a microphone
        if not mic_active():
            if win.mode is VisualMode.SPEAKING:
                target = syllable_target(now)
            else:
                target = 0.0
            state["level"] += (target - state["level"]) * 0.35
            win.set_voice_intensity(state["level"])

    def on_mode(mode: VisualMode) -> None:
        set_mode(mode)

    def on_auto(on: bool) -> None:
        if on:
            state["i"] = 0
            state["until"] = time.monotonic()

    def on_mic(on: bool) -> None:
        if mic is None:
            return
        (mic.start if on else mic.stop)()
        if on:
            state["mic_lost"] = False
            controls.set_mic_note(mic.source)

    controls.mode_selected.connect(on_mode)
    controls.auto_toggled.connect(on_auto)
    controls.mic_toggled.connect(on_mic)

    timer = QTimer()
    timer.setInterval(TICK_MS)
    timer.timeout.connect(tick)
    timer.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
