"""Committed engine settings, shared by the panel and the engine.

The panel writes picks here when Apply is pressed; the engine reads them
per turn (voice/model) and at startup (voice/model/persona).  The file is
the committed source of truth; in-memory picks are never written until
applied.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

SETTINGS = Path.home() / ".local/state/bella/settings.json"

KEYS = ("chat_model", "voice", "persona")
ENV = {"chat_model": "BELLA_CHAT_MODEL", "voice": "BELLA_TTS_VOICE",
       "persona": "BELLA_PROFILE"}


def _read(path: Path | None = None) -> dict:
    path = path or SETTINGS
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in KEYS and isinstance(v, str) and v}


def load_settings() -> dict:
    return _read()


def save_settings(settings: dict) -> dict:
    clean = {k: v for k, v in settings.items() if k in KEYS and v}
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(clean, indent=2, sort_keys=True) + "\n")
    return clean


def apply_picks(picks: dict) -> dict:
    """Merge picks into the committed settings, persist, and return them."""
    merged = {**load_settings(),
              **{k: v for k, v in picks.items() if k in KEYS and v}}
    return save_settings(merged)


def apply_to_env() -> dict:
    """Export committed settings into this process's environment (startup)."""
    settings = load_settings()
    for key, value in settings.items():
        os.environ[ENV[key]] = value
    return settings