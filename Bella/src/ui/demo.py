#!/usr/bin/env python3
"""Assessment bench for the visualizer: ``make ui-demo``.

Runs the REAL window (bubble, slide-out panel, menu, pickers) so every
panel control can be exercised exactly as shipped, plus a control strip:

* Theme buttons: one per theme in ``ripple_themes.THEMES`` (key ``t``
  cycles through them).
* Mode buttons: Loading, Speaking, Listening — speaking kept in the
  middle, so every transition can be watched.  Keys: ``1`` loading,
  ``2`` speaking, ``3`` listening.
* With the mic on, Listening and Speaking are GATED to your voice:
  speak and the bubble enters the armed mode; stop and, after a short
  hold, it falls back to the resting look — the same gate the real app
  applies to the engine's LISTENING state.  You mock both sides
  yourself: speak as the user (listening) or as Bella (speaking).
  Loading is static — it is the boot look, not voice-driven.
* ``Auto-cycle`` walks the armed mode hands-free.
* Without a mic the modes are manual and a synthetic voice drives
  speaking, so the waves can be judged anyway.
* **Overspeak view** (checkbox, key ``o``): mocks BOTH channels at once
  with independent synthetic voices — hers and a different rhythm for
  yours — each scaled by its own slider, so overlapping activity can be
  judged without speaking.  The ``hue tint`` checkbox enables the
  cross-channel hue coupling experiment (your level tints her speaking
  colour toward teal; ``HUE_TINT`` sets the strength).  Demo-only: the
  real app keeps ``hue_coupling`` at 0 unless enabled.

``BELLA_DEMO_SOURCE`` picks a specific PulseAudio source (the default
source is used otherwise).  Settings persist like the real app; point
``BELLA_UI_SETTINGS`` elsewhere for a scratch copy.
"""
import math
import os
import subprocess
import sys
import time
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QHBoxLayout,
                               QLabel, QPushButton, QSlider, QVBoxLayout,
                               QWidget)

from audio_processor import AudioProcessor
from ripple_themes import THEMES
from system_audio_listener import SystemAudioListener
from voice_visualizer import VoiceVisualizerWindow
from wave_math import VisualMode

TICK_MS = 30
# mic gate: level that opens it, level below which silence accumulates,
# and the continuous silence that closes it again
GATE_ON = 0.05
GATE_OFF = 0.03
GATE_HOLD_S = 0.6
# speaking sits between the other two, so the cycle shows every transition
AUTO_SEQUENCE = [(VisualMode.LOADING, 3.0), (VisualMode.SPEAKING, 5.0),
                 (VisualMode.LISTENING, 4.0)]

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


def user_target(now: float) -> float:
    """A different synthetic voice for the user channel (its own rhythm),
    so the two mocked channels are visibly independent in the overspeak
    view."""
    syllable = max(0.0, math.sin(now * 6.1 + 1.3))
    stress = 0.45 + 0.55 * (0.5 + 0.5 * math.sin(now * 2.7 + 0.4))
    return min(1.0, syllable * stress)


HUE_TINT = 0.45   # strength of the demo's cross-channel hue coupling


class DemoControls(QWidget):
    """Theme + mode strips next to the bubble. Emits; never touches the window."""

    mode_selected = Signal(object)   # VisualMode
    theme_selected = Signal(str)     # theme key
    auto_toggled = Signal(bool)
    mic_toggled = Signal(bool)

    # speaking stays between the other two
    ORDER = [VisualMode.LOADING, VisualMode.SPEAKING, VisualMode.LISTENING]
    LABELS = {VisualMode.LOADING: "Loading", VisualMode.SPEAKING: "Speaking",
              VisualMode.LISTENING: "Listening"}
    KEYS = {Qt.Key.Key_1: VisualMode.LOADING, Qt.Key.Key_2: VisualMode.SPEAKING,
            Qt.Key.Key_3: VisualMode.LISTENING}

    def __init__(self, mic_source=None, theme=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bella demo")
        self.setStyleSheet(CONTROLS_QSS)
        self._buttons = []
        self._theme_buttons = []
        self._theme_keys = list(THEMES)

        themes_row = QHBoxLayout()
        for key in self._theme_keys:
            b = QPushButton(THEMES[key].label)
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self.select_theme(k))
            themes_row.addWidget(b)
            self._theme_buttons.append((key, b))
        top = QWidget()
        top.setLayout(themes_row)

        modes_row = QHBoxLayout()
        for mode in self.ORDER:
            b = QPushButton(self.LABELS[mode])
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, m=mode: self.select(m))
            modes_row.addWidget(b)
            self._buttons.append((mode, b))
        mid = QWidget()
        mid.setLayout(modes_row)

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

        # overspeak view: both channels mocked independently
        self._overspeak = QCheckBox("Overspeak")
        self._tint = QCheckBox("hue tint")
        self._tint.setChecked(True)
        over_row = QHBoxLayout()
        over_row.addWidget(self._overspeak)
        over_row.addWidget(self._tint)
        over_row.addStretch(1)
        over = QWidget()
        over.setLayout(over_row)

        self._her_slider = QSlider(Qt.Orientation.Horizontal)
        self._her_slider.setRange(0, 100)
        self._her_slider.setValue(100)
        self._you_slider = QSlider(Qt.Orientation.Horizontal)
        self._you_slider.setRange(0, 100)
        self._you_slider.setValue(70)
        slide_row = QHBoxLayout()
        slide_row.addWidget(QLabel("her"))
        slide_row.addWidget(self._her_slider, 1)
        slide_row.addWidget(QLabel("you"))
        slide_row.addWidget(self._you_slider, 1)
        self._sliders = QWidget()
        self._sliders.setLayout(slide_row)
        self._sliders.setVisible(False)
        self._overspeak.toggled.connect(self._sliders.setVisible)

        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        v.addWidget(top)
        v.addWidget(mid)
        v.addWidget(low)
        v.addWidget(over)
        v.addWidget(self._sliders)
        v.addWidget(QLabel("keys: 1 loading - 2 speaking - 3 listening"
                           " - t theme - a auto - m mic - o overspeak"))
        self.set_mode(VisualMode.LOADING)
        self.set_theme(theme or self._theme_keys[0])

    # ---- overspeak view API (polled by main's tick) ----------------------

    def overspeak_on(self) -> bool:
        return self._overspeak.isChecked()

    def tint_on(self) -> bool:
        return self._tint.isChecked()

    def her_scale(self) -> float:
        return self._her_slider.value() / 100.0

    def you_scale(self) -> float:
        return self._you_slider.value() / 100.0

    def set_overspeak(self, on: bool) -> None:
        self._overspeak.setChecked(on)

    # ---- API used by main() and the tests --------------------------------

    def buttons(self):
        """``[(mode, button), ...]`` in display order."""
        return list(self._buttons)

    def theme_buttons(self):
        """``[(key, button), ...]`` in display order."""
        return list(self._theme_buttons)

    def select(self, mode: VisualMode) -> None:
        self._auto.blockSignals(True)
        self._auto.setChecked(False)          # a manual pick stops the cycle
        self._auto.blockSignals(False)
        self.set_mode(mode)
        self.mode_selected.emit(mode)

    def set_mode(self, mode: VisualMode) -> None:
        for m, b in self._buttons:
            b.setChecked(m is mode)

    def select_theme(self, key: str) -> None:
        self.set_theme(key)
        self.theme_selected.emit(key)

    def set_theme(self, key: str) -> None:
        for k, b in self._theme_buttons:
            b.setChecked(k == key)

    def cycle_theme(self) -> None:
        """Select the next theme in registry order (the ``t`` key)."""
        current = next((k for k, b in self._theme_buttons if b.isChecked()),
                       self._theme_keys[0])
        i = self._theme_keys.index(current)
        self.select_theme(self._theme_keys[(i + 1) % len(self._theme_keys)])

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
        elif e.key() == Qt.Key.Key_T:
            self.cycle_theme()
        elif e.key() == Qt.Key.Key_A:
            self._auto.toggle()
        elif e.key() == Qt.Key.Key_M:
            if self._mic.isEnabled():
                self._mic.toggle()
        elif e.key() == Qt.Key.Key_O:
            self._overspeak.toggle()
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
    win = VoiceVisualizerWindow(trace=False, load_catalog=True,
                                sound_driven=False)   # the bench drives modes itself
    win.show()

    source = detect_mic_source()
    controls = DemoControls(mic_source=source, theme=win.settings.theme)
    controls.show()

    state = {"level": 0.0, "mic_lost": False, "armed": VisualMode.LOADING,
             "gate": False, "silence": 0.0, "i": 0, "until": 0.0}

    def on_intensity(v: float) -> None:
        state["level"] = v          # tick() decides what to forward

    mic = MicInput(source, on_intensity) if source else None
    if mic:
        mic.start()

    def mic_live() -> bool:
        return mic is not None and mic.running

    def set_armed(mode: VisualMode) -> None:
        state["armed"] = mode
        state["gate"] = False
        state["silence"] = 0.0
        controls.set_mode(mode)

    def tick() -> None:
        now = time.monotonic()
        if controls.overspeak_on():
            # both channels mocked independently: her synthetic voice and
            # a different rhythm for the user, each scaled by its slider
            her = syllable_target(now) * controls.her_scale()
            you = user_target(now) * controls.you_scale()
            win.set_mode(VisualMode.SPEAKING)          # panel status
            win.bubble.set_channels(True, True, False)  # both channels up
            win.set_voice_intensity(her)
            win.bubble.set_user_intensity(you)
            win.bubble.hue_coupling = HUE_TINT if controls.tint_on() else 0.0
            state["was_overspeak"] = True
            return
        if state.get("was_overspeak"):
            state["was_overspeak"] = False
            win.bubble.hue_coupling = 0.0
            win.bubble.set_user_intensity(0.0)
        if mic and mic.running and not mic.alive and not state["mic_lost"]:
            state["mic_lost"] = True
            controls.set_mic_note("mic lost - synthetic voice")
        if controls.auto_on() and now >= state["until"]:
            state["i"] = (state["i"] + 1) % len(AUTO_SEQUENCE)
            mode, length = AUTO_SEQUENCE[state["i"]]
            state["until"] = now + length
            set_armed(mode)

        armed = state["armed"]
        gated = mic_live() and armed is not VisualMode.LOADING
        if gated:
            # the mic gates the armed mode: voice opens it, a short
            # continuous silence closes it back to the resting look
            level = state["level"]
            if level > GATE_ON:
                state["gate"] = True
                state["silence"] = 0.0
            elif state["gate"]:
                state["silence"] = (state["silence"] + TICK_MS / 1000.0
                                    if level < GATE_OFF else 0.0)
                if state["silence"] >= GATE_HOLD_S:
                    state["gate"] = False
                    state["silence"] = 0.0
            win.set_mode(armed if state["gate"] else VisualMode.IDLE)
            # rest means no voice input, like the real app (where the
            # intensity tap hears Bella's output, silent while you talk)
            win.set_voice_intensity(state["level"] if state["gate"] else 0.0)
        else:
            # manual modes (no live mic, or Loading): a synthetic voice
            # drives speaking so the waves can be judged without a microphone
            win.set_mode(armed)
            target = syllable_target(now) if armed is VisualMode.SPEAKING else 0.0
            state["level"] += (target - state["level"]) * 0.35
            win.set_voice_intensity(state["level"])

    def on_mode(mode: VisualMode) -> None:
        set_armed(mode)

    def on_theme(key: str) -> None:
        win.apply_settings(replace(win.settings, theme=key))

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
    controls.theme_selected.connect(on_theme)
    controls.auto_toggled.connect(on_auto)
    controls.mic_toggled.connect(on_mic)

    set_armed(VisualMode.LOADING)
    timer = QTimer()
    timer.setInterval(TICK_MS)
    timer.timeout.connect(tick)
    timer.start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
