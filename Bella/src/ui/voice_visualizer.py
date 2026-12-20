#!/usr/bin/env python3
"""Bella voice visualizer window (PySide6).

A frameless, translucent, always-on-top bubble that follows Bella's voice,
with an expandable panel that slides out to the right.

* Drag the bubble to move it (uses the compositor's native move, which is
  the Wayland-safe way; falls back to manual moves where unavailable).
* Double-click the bubble, or use the menu, to open/close the panel.
* Right-click for the quick menu.
* Modes are SOUND-DRIVEN (SoundModeDecider): her voice on the output tap
  means SPEAKING, your voice on the mic tap means LISTENING (output wins —
  the mic hears her speakers).  The engine's trace only decides LOADING
  (boot/warmup) — the one thing no microphone can hear.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QTimer, Qt, Signal
from PySide6.QtGui import QActionGroup, QKeyEvent
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLayout, QMenu, QMessageBox, QWidget,
)

import settings_store
from bubble_widget import BubbleWidget
from endpoint_catalog import CatalogLoader, read_current
from panel_widget import PANEL_WIDTH, STATUS, PanelWidget
from sound_modes import SoundModeDecider
from trace_status import TraceTail
from ui_settings import UiSettings, load_settings, save_settings
from ripple_themes import THEMES
from wave_math import VisualMode

DEFAULT_SIZE = 200
DEFAULT_POSITION = (100, 100)
TRACE_POLL_MS = 100

APP_DIR = Path(__file__).resolve().parents[3]
SCRIPTS = APP_DIR / "Bella" / "scripts"


def _run_update() -> tuple[bool, str]:
    """Fast-forward the checkout. Returns (changed, message); raises if refused."""
    done = subprocess.run(
        ["bash", str(SCRIPTS / "bella-update.sh")],
        capture_output=True, text=True,
    )
    out = (done.stdout + done.stderr).strip()
    if done.returncode != 0:
        raise RuntimeError(out or "update failed")
    return "Updated to" in out, out


def _restart() -> None:
    """Detached, so it survives this window closing with the engine."""
    subprocess.Popen(
        ["bash", str(SCRIPTS / "bella-restart.sh")],
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
SOUND_TICK_MS = 30
BOOT_GRACE_S = 15.0     # no engine trace at all within this long after
                        # boot -> give up on LOADING, run on sound alone
SAVE_DEBOUNCE_MS = 400
PANEL_ANIM_MS = 220
SIZES = [150, 200, 250, 300, 350, 400]
OPACITIES = [1.0, 0.85, 0.7, 0.55, 0.4]
# hue coupling strengths offered in the menu (0 = off)
COUPLINGS = [("Off", 0.0), ("Subtle", 0.2), ("Medium", 0.45), ("Strong", 0.8)]

MENU_QSS = """
QMenu { background: #181a26; color: #dfe2f0; border: 1px solid rgba(255,255,255,0.10);
  border-radius: 12px; padding: 6px; }
QMenu::item { padding: 7px 24px 7px 14px; border-radius: 8px; }
QMenu::item:selected { background: #2a2d42; }
QMenu::item:disabled { color: #8a90a6; }
QMenu::separator { height: 1px; background: rgba(255,255,255,0.08); margin: 5px 6px; }
"""

DIALOG_QSS = """
QMessageBox { background: #171925; color: #c9cde0; }
QMessageBox QLabel { color: #c9cde0; }
QMessageBox QPushButton { background: #1d1f2b; border: 1px solid rgba(255,255,255,0.12);
  color: #c9cde0; border-radius: 10px; min-height: 30px; padding: 0 14px; }
QMessageBox QPushButton:hover { background: #2a2d42; }
"""


def _is_engine_process(pid: int) -> bool:
    """True if ``pid`` looks like Bella's engine (guards the exit signal)."""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return b"main.py" in f.read()
    except OSError:
        return False


class VoiceVisualizerWindow(QWidget):
    """Top-level window hosting the bubble and the slide-out panel."""

    # Unsaved picks; Apply commits them to settings (persona restarts).
    # Payload: pending_changes.PendingChanges.
    pending_changed = Signal(object)

    def __init__(self, size: Optional[int] = None, position=None,
                 settings: Optional[UiSettings] = None, trace=True,
                 load_catalog: bool = True, persist: bool = True,
                 sound_driven: bool = True):
        super().__init__()
        self.settings = (settings or load_settings()).clamped()
        if size:
            self.settings = replace(self.settings, size=size).clamped()
        self._persist = persist
        self._sound_driven = sound_driven
        self._mode = VisualMode.LOADING   # boot: warming up until the mic is ready
        self._panel_open = False
        self._had_engine_state = False     # engine left WARMUP this run
        self._boot_t = time.monotonic()
        self._output_level = 0.0           # latest output (her voice) intensity
        self._mic_level = 0.0              # latest mic (user voice) intensity
        self._echo_gain = 1.0              # echo gate: how much mic is really the user

        self.setWindowTitle("Bella")
        self._apply_flags()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        self.bubble = BubbleWidget(self.settings)
        self.panel = PanelWidget(self.settings)
        self.holder = QWidget()                       # clips the sliding panel
        hl = QHBoxLayout(self.holder)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self.panel, 0, Qt.AlignmentFlag.AlignTop)
        self.holder.setMaximumWidth(0)
        self.holder.setVisible(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
        layout.addWidget(self.bubble, 0, Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.holder, 0, Qt.AlignmentFlag.AlignTop)

        self._anim = QPropertyAnimation(self.holder, b"maximumWidth", self)
        self._anim.setDuration(PANEL_ANIM_MS)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._after_anim)

        self.bubble.drag_requested.connect(self._start_drag)
        self.bubble.double_clicked.connect(self.toggle_panel)
        self.bubble.context_requested.connect(
            lambda pos: self._show_menu(pos.toPoint()))
        self.panel.settings_changed.connect(self.apply_settings)
        self.panel.pending_changed.connect(self.pending_changed)
        self.panel.apply_requested.connect(self._apply_pending)
        self.panel.collapse_requested.connect(self.toggle_panel)
        self.panel.quit_requested.connect(self.exit_all)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DEBOUNCE_MS)
        self._save_timer.timeout.connect(lambda: save_settings(self.settings))

        self._tail: Optional[TraceTail] = TraceTail() if trace else None
        if self._tail is not None:
            self._trace_timer = QTimer(self)
            self._trace_timer.setInterval(TRACE_POLL_MS)
            self._trace_timer.timeout.connect(self._poll_trace)
            self._trace_timer.start()

        self._decider: Optional[SoundModeDecider] = None
        if self._sound_driven:
            self._decider = SoundModeDecider()
            self._last_sound_t = time.monotonic()
            self._sound_timer = QTimer(self)
            self._sound_timer.setInterval(SOUND_TICK_MS)
            self._sound_timer.timeout.connect(self._sound_tick)
            self._sound_timer.start()

        self.panel.set_catalog(self._with_settings(read_current()))
        self._loader = CatalogLoader(self)
        self._loader.loaded.connect(self._on_catalog)
        if load_catalog:
            self._loader.refresh()

        self.setWindowOpacity(self.settings.opacity)
        if position:
            self.move(*position)   # honoured on X11; compositors may ignore it on Wayland

    # ---- state ----------------------------------------------------------

    @property
    def mode(self) -> VisualMode:
        return self._mode

    def set_mode(self, mode: VisualMode) -> None:
        self._mode = mode
        self.bubble.set_mode(mode)
        self.panel.set_mode(mode)

    def set_voice_intensity(self, intensity: float) -> None:
        """Called from the output audio processor (0..1) — her voice leaving
        the speakers.  Feeds the bubble and remembers the level; the mode
        decision happens on the sound timer (SoundModeDecider)."""
        self._output_level = intensity
        self.bubble.set_intensity(intensity)

    def set_voice_bands(self, bands) -> None:
        """Per-band energies from the audio processor (spectrum-pond theme)."""
        self.bubble.set_bands(bands)

    def set_mic_intensity(self, intensity: float) -> None:
        """Called from the mic audio processor (0..1) — the user's input
        channel, tapped independently of the engine."""
        self._mic_level = intensity

    def set_echo_gain(self, gain: float) -> None:
        """Called from the echo gate (0..1): how much of the mic sound is
        the user rather than echo of her output."""
        self._echo_gain = min(max(float(gain), 0.0), 1.0)

    def _engine_loading(self) -> bool:
        """LOADING is the one mode sound cannot decide: the engine is
        booting (no state yet this run, or WARMUP).  With no engine at
        all, the boot grace expires and the sound rules take over."""
        if self._tail is None or self._had_engine_state:
            return False
        if self._tail.state is not None:
            return True
        return (time.monotonic() - self._boot_t) < BOOT_GRACE_S

    def _sound_tick(self) -> None:
        """The sound-driven decision, on a fixed timer: the mode (panel
        status, output priority) and the two independent channel flags
        that drive the bubble's theme layers."""
        assert self._decider is not None
        now = time.monotonic()
        dt = now - self._last_sound_t
        self._last_sound_t = now
        mic_eff = self._mic_level * self._echo_gain
        loading = self._engine_loading()
        mode = self._decider.update(dt, self._output_level, mic_eff,
                                    loading=loading)
        if mode is not self._mode:
            self._mode = mode
            self.panel.set_mode(mode)
        self.bubble.set_channels(self._decider.output_active,
                                 self._decider.mic_active, loading)
        self.bubble.set_user_intensity(mic_eff)

    def _poll_trace(self) -> None:
        """Maintain the boot/warmup flag only — every other mode decision
        is sound-driven (SoundModeDecider), not engine-state-driven."""
        assert self._tail is not None
        self._tail.poll()
        state = self._tail.state
        if state is None:
            if self._had_engine_state:
                # trace was reset: a new engine run is booting -> LOADING
                self._had_engine_state = False
                self._boot_t = time.monotonic()
        elif state.upper() != "WARMUP":
            self._had_engine_state = True

    # ---- settings -------------------------------------------------------

    def _apply_flags(self) -> None:
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
        if getattr(self, "settings", UiSettings()).always_on_top:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    def apply_settings(self, new: UiSettings) -> None:
        new = new.clamped()
        old, self.settings = self.settings, new
        self.bubble.apply_settings(new)
        self.setWindowOpacity(new.opacity)
        if new.always_on_top != old.always_on_top:
            visible = self.isVisible()
            self._apply_flags()          # flags change hides the window
            if visible:
                self.show()
        if self.panel._settings != new:
            self.panel.load_settings(new)
        if self._persist:
            self._save_timer.start()

    # ---- panel ----------------------------------------------------------

    def toggle_panel(self) -> None:
        self.set_panel_open(not self._panel_open)

    def set_panel_open(self, open_: bool) -> None:
        if open_ == self._panel_open:
            return
        self._panel_open = open_
        self.holder.setVisible(True)
        self._anim.stop()
        self._anim.setStartValue(self.holder.maximumWidth())
        self._anim.setEndValue(PANEL_WIDTH if open_ else 0)
        self._anim.start()

    def _after_anim(self) -> None:
        if not self._panel_open:
            self.holder.setVisible(False)

    @property
    def panel_open(self) -> bool:
        return self._panel_open

    # ---- window interaction ---------------------------------------------

    def _start_drag(self) -> None:
        handle = self.windowHandle()
        if handle is not None and handle.startSystemMove():
            return
        # Fallback for platforms without native move support.
        self._manual_drag_origin = self.pos() - self.cursor().pos()
        self._manual_timer = QTimer(self)
        self._manual_timer.setInterval(16)

        def step():
            if QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
                self.move(self.cursor().pos() + self._manual_drag_origin)
            else:
                self._manual_timer.stop()
        self._manual_timer.timeout.connect(step)
        self._manual_timer.start()

    def _show_menu(self, global_pos: QPoint) -> None:
        self._build_menu().exec(global_pos)

    def update_bella(self) -> None:
        try:
            changed, message = _run_update()
        except RuntimeError as exc:
            QMessageBox.warning(self, "Update Bella", str(exc))
            return
        if not changed:
            QMessageBox.information(self, "Update Bella", message)
            return
        QMessageBox.information(self, "Update Bella", f"{message}\n\nRestarting Bella…")
        _restart()

    def _apply_pending(self, pending) -> None:
        if pending.persona and not self._confirm_new_session():
            return
        settings_store.apply_picks({
            "chat_model": pending.chat_model,
            "voice": pending.voice,
            "persona": pending.persona,
        })
        if pending.persona:
            _restart()
        else:
            self.panel.apply_pending()

    def _confirm_new_session(self) -> bool:
        box = QMessageBox(self)
        box.setWindowTitle("New session")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText("Start a new session?\nYour current chat will be reset.")
        apply = box.addButton("Apply", QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        apply.setStyleSheet(
            "background:#2b3a5f; border:1px solid rgba(138,164,255,0.6);"
            "color:#e6eaf7; border-radius:10px; min-height:30px; padding:0 14px;")
        box.setStyleSheet(DIALOG_QSS)
        box.exec()
        return box.clickedButton() is apply

    def _with_settings(self, cat):
        saved = settings_store.load_settings()
        if saved.get("chat_model"):
            cat.chat_model = saved["chat_model"]
        if saved.get("voice"):
            cat.tts_voice = saved["voice"]
        if saved.get("persona"):
            cat.active_profile = saved["persona"]
        return cat

    def _on_catalog(self, cat) -> None:
        self.panel.set_catalog(self._with_settings(cat))

    def _build_menu(self) -> QMenu:
        menu = QMenu(self)
        menu.setStyleSheet(MENU_QSS)
        text, _ = STATUS[self._mode]
        header = menu.addAction(f"● {text}")
        header.setEnabled(False)
        menu.addAction("Close panel" if self._panel_open else "Open panel",
                       self.toggle_panel)
        menu.addSeparator()

        theme_menu = menu.addMenu("Theme")
        group = QActionGroup(theme_menu)
        for key, theme in THEMES.items():
            act = theme_menu.addAction(theme.label)
            act.setCheckable(True)
            act.setChecked(key == self.settings.theme)
            group.addAction(act)
            act.triggered.connect(lambda _=False, key=key: self.apply_settings(
                replace(self.settings, theme=key)))
        size_menu = menu.addMenu("Size")
        group = QActionGroup(size_menu)
        for s in SIZES:
            act = size_menu.addAction(f"{s} px")
            act.setCheckable(True)
            act.setChecked(s == self.settings.size)
            group.addAction(act)
            act.triggered.connect(lambda _=False, s=s: self.apply_settings(
                replace(self.settings, size=s)))
        op_menu = menu.addMenu("Opacity")
        group = QActionGroup(op_menu)
        for o in OPACITIES:
            act = op_menu.addAction(f"{round(o * 100)}%")
            act.setCheckable(True)
            act.setChecked(abs(o - self.settings.opacity) < 0.01)
            group.addAction(act)
            act.triggered.connect(lambda _=False, o=o: self.apply_settings(
                replace(self.settings, opacity=o)))
        top = menu.addAction("Always on top")
        top.setCheckable(True)
        top.setChecked(self.settings.always_on_top)
        top.triggered.connect(lambda on: self.apply_settings(
            replace(self.settings, always_on_top=on)))
        coup_menu = menu.addMenu("Hue coupling")
        group = QActionGroup(coup_menu)
        for label, value in COUPLINGS:
            act = coup_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(abs(self.settings.hue_coupling - value) < 0.01)
            group.addAction(act)
            act.triggered.connect(lambda _=False, v=value: self.apply_settings(
                replace(self.settings, hue_coupling=v)))
        menu.addSeparator()
        menu.addAction("Update Bella…", self.update_bella)
        menu.addAction("Quit Bella", self.exit_all)
        return menu

    def exit_all(self) -> None:
        """Quit the UI and ask the engine (our parent) to shut down too."""
        ppid = os.getppid()
        if ppid > 1 and _is_engine_process(ppid):
            try:
                os.kill(ppid, signal.SIGTERM)
            except OSError:
                pass
        self.close()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape or (
                event.key() == Qt.Key.Key_Q
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.close()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._persist:
            save_settings(self.settings)
        super().closeEvent(event)
        QApplication.quit()


def main() -> int:
    app = QApplication(sys.argv)
    win = VoiceVisualizerWindow(position=DEFAULT_POSITION)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
