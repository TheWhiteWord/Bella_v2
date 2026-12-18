"""Persistent, validated UI settings (Qt-free).

Stored as JSON under ``$XDG_CONFIG_HOME/bella/ui.json`` (override with
``BELLA_UI_SETTINGS``).  Loading never raises: a missing or corrupt file gives
defaults, unknown keys are ignored and every value is clamped to its range.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from ripple_themes import DEFAULT_THEME, THEMES

# name: (min, max)
LIMITS = {
    "size": (150, 400),
    "opacity": (0.2, 1.0),
    "hue_speed": (0.0, 1.0),
    "saturation": (0.0, 1.0),
    "wave_offset": (0.0, 1.0),
    "screen_glow": (0.0, 1.0),
    "sensitivity": (0.5, 4.0),
    "hue_coupling": (0.0, 1.0),
}


@dataclass
class UiSettings:
    size: int = 200
    opacity: float = 0.85
    always_on_top: bool = True
    hue_speed: float = 0.04       # speaking-hue drift, wheel turns per second
    saturation: float = 1.0
    wave_offset: float = 0.25     # ring hue offset relative to the ribbon
    screen_glow: float = 0.4      # glass highlight + outer glow strength
    sensitivity: float = 2.0      # intensity ** (1 / sensitivity)
    hue_coupling: float = 0.0     # user channel tints her speaking hue (0 = off)
    theme: str = DEFAULT_THEME    # key into ripple_themes.THEMES

    def clamped(self) -> "UiSettings":
        data = asdict(self)
        for name, (lo, hi) in LIMITS.items():
            data[name] = min(max(data[name], lo), hi)
        data["size"] = int(round(data["size"]))
        data["always_on_top"] = bool(data["always_on_top"])
        if data["theme"] not in THEMES:
            data["theme"] = DEFAULT_THEME
        return UiSettings(**data)


def settings_path() -> Path:
    override = os.getenv("BELLA_UI_SETTINGS")
    if override:
        return Path(override)
    base = os.getenv("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "bella" / "ui.json"


def load_settings(path: Path | None = None) -> UiSettings:
    path = path or settings_path()
    defaults = UiSettings()
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return defaults
    if not isinstance(raw, dict):
        return defaults
    values = asdict(defaults)
    for f in fields(UiSettings):
        if f.name in raw:
            try:
                values[f.name] = type(getattr(defaults, f.name))(raw[f.name])
            except (TypeError, ValueError):
                pass
    return UiSettings(**values).clamped()


def save_settings(settings: UiSettings, path: Path | None = None) -> bool:
    path = path or settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(settings.clamped()), indent=2))
        tmp.replace(path)
        return True
    except OSError:
        return False
