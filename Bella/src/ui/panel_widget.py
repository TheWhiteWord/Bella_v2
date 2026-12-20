"""The expandable panel that slides out of the bubble."""
from __future__ import annotations

from dataclasses import replace
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QPushButton, QSlider, QVBoxLayout, QWidget)

from endpoint_catalog import Catalog
from pending_changes import PendingChanges
from ripple_themes import THEMES
from ui_settings import LIMITS, UiSettings
from wave_math import LISTENING_RGB, LOADING_RGB, VisualMode

PANEL_WIDTH = 340

STATUS = {  # mode -> (label, colour)
    VisualMode.LOADING: ("Loading", "#%02x%02x%02x" % LOADING_RGB),
    VisualMode.IDLE: ("Idle", "#8a90a6"),
    VisualMode.LISTENING: ("Listening", "#%02x%02x%02x" % LISTENING_RGB),
    VisualMode.SPEAKING: ("Speaking", "#ff5d73"),
}

QSS = """
QFrame#panel { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #171925, stop:1 #12131b);
  border: 1px solid rgba(255,255,255,0.09); border-radius: 20px; }
QLabel { color: #c9cde0; background: transparent; font-size: 13px; }
QLabel#title { color: #eceef5; font-size: 17px; font-weight: 600; }
QLabel#section { color: #8a90a6; font-size: 11px; font-weight: 600; letter-spacing: 1.5px; }
QLabel#notice { color: #f5b84b; font-size: 12px; }
QLabel#hint, QLabel#value { color: #8a90a6; font-size: 11.5px; }
QLabel#ok { color: #7fe0b0; font-size: 11.5px; }
QLabel#down { color: #f5b84b; font-size: 11.5px; }
QComboBox { background: #0d0e15; border: 1px solid rgba(255,255,255,0.08); border-radius: 12px;
  padding: 8px 12px; min-height: 28px; color: #eceef5; }
QComboBox:disabled { color: #b4b9cc; }
QComboBox[pending="true"] { border-color: #f5b84b; }
QComboBox QAbstractItemView { background: #12131b; color: #eceef5; selection-background-color: #2a2d42; }
QSlider::groove:horizontal { height: 4px; background: #2a2d42; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #ff5d73; border-radius: 2px; }
QSlider::handle:horizontal { background: #ffffff; width: 16px; height: 16px; margin: -6px 0; border-radius: 8px; }
QCheckBox { color: #c9cde0; spacing: 10px; min-height: 44px; }
QCheckBox::indicator { width: 40px; height: 22px; border-radius: 11px; background: #2a2d42; }
QCheckBox::indicator:checked { background: #ff5d73; }
QPushButton { background: transparent; border: 1px solid rgba(255,255,255,0.12); color: #c9cde0;
  border-radius: 10px; min-height: 34px; padding: 0 14px; }
QPushButton#discard { min-height: 28px; padding: 0 10px; font-size: 12px; }
QPushButton#apply { min-height: 28px; padding: 0 10px; font-size: 12px;
  border-color: rgba(138,164,255,0.55); color: #dfe3f5; }
QPushButton#quit { border-color: rgba(255,120,120,0.45); color: #ff9a9a; }
QPushButton:hover { background: rgba(255,255,255,0.06); }
QPushButton:focus, QSlider:focus, QCheckBox:focus, QComboBox:focus { border-color: #8aa4ff; }
"""

# (settings field, label, slider scale, number formatter)
SLIDERS = [
    ("size", "Size", 1, lambda v: f"{int(v)} px"),
    ("opacity", "Opacity", 100, lambda v: f"{round(v * 100)}%"),
    ("hue_speed", "Hue speed", 100, lambda v: f"{v:.2f}"),
    ("saturation", "Saturation", 100, lambda v: f"{v:.2f}"),
    ("wave_offset", "Wave offset", 100, lambda v: f"{v:.2f}"),
    ("screen_glow", "Screen glow", 100, lambda v: f"{round(v * 100)}%"),
]


class PanelWidget(QFrame):
    settings_changed = Signal(object)   # UiSettings
    pending_changed = Signal(object)    # PendingChanges (unsaved picks)
    apply_setting = Signal(str, str)   # (kind, value) the user asked to apply
    quit_requested = Signal()
    collapse_requested = Signal()

    def __init__(self, settings: UiSettings, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(QSS)
        self.setFixedWidth(PANEL_WIDTH)
        self._settings = settings
        self._rows: dict[str, tuple[QSlider, QLabel]] = {}
        self._pending = PendingChanges()
        self._current: dict[str, Optional[str]] = {"chat_model": None, "voice": None,
                                                   "persona": None}

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 14)
        root.setSpacing(6)

        # header
        head = QHBoxLayout()
        col = QVBoxLayout()
        title = QLabel("Bella")
        title.setObjectName("title")
        self._status = QLabel()
        col.addWidget(title)
        col.addWidget(self._status)
        head.addLayout(col, 1)
        collapse = QPushButton("›")
        collapse.setAccessibleName("Collapse panel")
        collapse.setFixedSize(34, 34)
        collapse.clicked.connect(self.collapse_requested)
        head.addWidget(collapse)
        root.addLayout(head)
        self.set_mode(VisualMode.LOADING)

        # session: voice/model apply live on the next reply; persona restarts
        root.addSpacing(10)
        root.addWidget(self._section("SESSION"))
        self._persona, self._persona_apply = self._picker("Persona", "persona", root)
        self._model, self._model_apply = self._picker("Chat model", "chat_model", root)
        self._voice, self._voice_apply = self._picker("Voice", "voice", root)
        self._controls = {"persona": (self._persona, self._persona_apply),
                         "chat_model": (self._model, self._model_apply),
                         "voice": (self._voice, self._voice_apply)}
        self._persona_warn = QLabel("Applies by restarting — current chat resets.")
        self._persona_warn.setObjectName("down")
        self._persona_warn.setWordWrap(True)
        self._persona_warn.setVisible(False)
        root.addWidget(self._persona_warn)
        self._discard = QPushButton("Discard")
        self._discard.setObjectName("discard")
        self._discard.setVisible(False)
        self._discard.clicked.connect(self.discard_pending)
        root.addWidget(self._discard)

        # look
        root.addSpacing(8)
        root.addWidget(self._section("LOOK"))
        self._theme = QComboBox()
        self._theme.setAccessibleName("Theme")
        for key, theme in THEMES.items():
            self._theme.addItem(theme.label, key)
            self._theme.setItemData(self._theme.count() - 1, theme.description,
                                    Qt.ItemDataRole.ToolTipRole)
        self._theme.activated.connect(self._on_theme)
        root.addWidget(QLabel("Theme"))
        root.addWidget(self._theme)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        for row, (name, label, scale, fmt) in enumerate(SLIDERS):
            lo, hi = LIMITS[name]
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(int(round(lo * scale)), int(round(hi * scale)))
            slider.setAccessibleName(label)
            val = QLabel()
            val.setObjectName("value")
            val.setMinimumWidth(52)
            val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(slider, row, 1)
            grid.addWidget(val, row, 2)
            grid.setRowMinimumHeight(row, 30)
            slider.valueChanged.connect(lambda v, n=name, s=scale: self._on_slider(n, v / s))
            self._rows[name] = (slider, val)
        grid.setColumnStretch(1, 1)
        root.addLayout(grid)

        self._top = QCheckBox("Always on top  (best effort on Wayland)")
        self._top.toggled.connect(self._on_top)
        root.addWidget(self._top)

        # footer
        foot = QHBoxLayout()
        self._endpoint = QLabel("")
        self._endpoint.setObjectName("ok")
        foot.addWidget(self._endpoint, 1)
        quit_btn = QPushButton("Quit Bella")
        quit_btn.setObjectName("quit")
        quit_btn.clicked.connect(self.quit_requested)
        foot.addWidget(quit_btn)
        root.addSpacing(4)
        root.addLayout(foot)

        self.load_settings(settings)

    # ---- helpers --------------------------------------------------------

    @staticmethod
    def _section(text: str) -> QLabel:
        lab = QLabel(text)
        lab.setObjectName("section")
        return lab

    def _picker(self, label: str, kind: str, root: QVBoxLayout):
        root.addWidget(QLabel(label))
        row = QHBoxLayout()
        box = QComboBox()
        box.setAccessibleName(label)
        box.setProperty("kind", kind)
        box.setProperty("pending", False)
        box.setEnabled(False)
        box.setToolTip("Applies on the next reply" if kind != "persona"
                       else "Starts a new session")
        box.activated.connect(lambda _i, b=box, k=kind: self._on_pick(k, b))
        apply_btn = QPushButton("Apply")
        apply_btn.setObjectName("apply")
        apply_btn.setVisible(False)
        apply_btn.clicked.connect(lambda: self.apply_setting.emit(kind, box.currentText()))
        row.addWidget(box, 1)
        row.addWidget(apply_btn)
        root.addLayout(row)
        return box, apply_btn

    def _on_pick(self, kind: str, box: QComboBox) -> None:
        value = box.currentText()
        self._pending = self._pending.with_choice(kind, value, self._current[kind])
        self._refresh_pickers()
        self.pending_changed.emit(self._pending)

    def _refresh_pickers(self) -> None:
        for kind, (box, apply_btn) in self._controls.items():
            dirty = getattr(self._pending, kind) is not None
            apply_btn.setVisible(dirty)
            box.setProperty("pending", dirty)
            box.style().unpolish(box)
            box.style().polish(box)
        self._persona_warn.setVisible(self._pending.persona is not None)
        self._discard.setVisible(not self._pending.is_empty)

    def _boxes(self) -> dict:
        return {"persona": self._persona, "chat_model": self._model, "voice": self._voice}

    def discard_pending(self) -> None:
        """Forget all picks and put the pickers back on the current values."""
        self._pending = PendingChanges()
        for kind, box in self._boxes().items():
            if self._current[kind]:
                box.setCurrentText(self._current[kind])
        self._refresh_pickers()
        self.pending_changed.emit(self._pending)

    def set_committed(self, kind: str, value: str) -> None:
        """Mark one picker as applied: commit it and clear its pending pick."""
        self._current[kind] = value
        self._pending = replace(self._pending, **{kind: None})
        self._refresh_pickers()
        self.pending_changed.emit(self._pending)

    @property
    def pending(self) -> PendingChanges:
        return self._pending

    def _on_slider(self, name: str, value: float) -> None:
        if getattr(self, "_loading", False):
            return
        self._settings = replace(self._settings, **{name: value}).clamped()
        fmt = next(f for n, _, _, f in SLIDERS if n == name)
        self._rows[name][1].setText(fmt(getattr(self._settings, name)))
        self.settings_changed.emit(self._settings)

    def _on_theme(self, index: int) -> None:
        if getattr(self, "_loading", False):
            return
        self._settings = replace(self._settings, theme=self._theme.itemData(index))
        self.settings_changed.emit(self._settings)

    def _on_top(self, on: bool) -> None:
        if getattr(self, "_loading", False):
            return
        self._settings = replace(self._settings, always_on_top=on)
        self.settings_changed.emit(self._settings)

    # ---- public API -----------------------------------------------------

    def load_settings(self, settings: UiSettings) -> None:
        """Push settings into the controls without emitting changes."""
        self._loading = True
        self._settings = settings
        for name, label, scale, fmt in SLIDERS:
            slider, val = self._rows[name]
            slider.setValue(int(round(getattr(settings, name) * scale)))
            val.setText(fmt(getattr(settings, name)))
        self._top.setChecked(settings.always_on_top)
        self._theme.setCurrentIndex(max(0, self._theme.findData(settings.theme)))
        self._loading = False

    def set_mode(self, mode: VisualMode) -> None:
        text, colour = STATUS[mode]
        self._status.setText(f'<span style="color:{colour}">●</span>&nbsp;{text}')

    def set_catalog(self, cat: Catalog) -> None:
        self._current = {"chat_model": cat.chat_model, "voice": cat.tts_voice,
                         "persona": cat.active_profile}
        self._fill(self._persona, cat.active_profile, cat.profiles, self._pending.persona)
        self._fill(self._model, cat.chat_model, cat.chat_models, self._pending.chat_model)
        self._fill(self._voice, cat.tts_voice, cat.voices, self._pending.voice)
        if cat.base_url:
            host = cat.base_url.split("://", 1)[-1]
            self._endpoint.setObjectName("ok" if cat.reachable else "down")
            self._endpoint.setText(("● " if cat.reachable else "○ offline · ") + host)
            self._endpoint.style().unpolish(self._endpoint)
            self._endpoint.style().polish(self._endpoint)
        self._refresh_pickers()

    @staticmethod
    def _fill(box: QComboBox, current: Optional[str], options: list,
              pending: Optional[str] = None) -> None:
        box.clear()
        items = list(options)
        if current and current not in items:
            items.insert(0, current)
        # the picker is only useful when there is something to choose from
        box.setEnabled(len(items) > 1)
        box.addItems(items or ["(not configured)"])
        chosen = pending if pending in items else current
        if chosen:
            box.setCurrentText(chosen)
