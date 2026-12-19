"""Committed and pending engine picks, surviving a restart.

The panel lets you pick a chat model, TTS voice or persona, but the running
engine can't apply them; they show as "restart to apply".  The picks are
mirrored to a pending file; the next start merges them into the settings
file, exports them as environment variables and clears the pending file.
Settings are the committed defaults, so a pick survives restarts until
changed or discarded.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

STATE_DIR = Path.home() / ".local/state/bella"
PENDING = STATE_DIR / "pending.json"
SETTINGS = STATE_DIR / "settings.json"

KEYS = ("chat_model", "voice", "persona")
ENV = {"chat_model": "BELLA_CHAT_MODEL", "voice": "BELLA_TTS_VOICE",
       "persona": "BELLA_PROFILE"}


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in KEYS and isinstance(v, str) and v}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def save_pending(picks: dict) -> None:
    """Mirror the unsaved picks; an empty mapping removes the pending file."""
    picks = {k: v for k, v in picks.items() if k in KEYS and v}
    if picks:
        _write(PENDING, picks)
    else:
        PENDING.unlink(missing_ok=True)


def clear_pending() -> None:
    PENDING.unlink(missing_ok=True)


def load_settings() -> dict:
    return _read(SETTINGS)


def apply_saved() -> dict:
    """Merge pending picks into settings, persist them, and export them.

    Returns the effective settings.  Safe to call on every start.
    """
    settings = load_settings()
    pending = _read(PENDING)
    merged = {**settings, **pending}
    if pending:
        _write(SETTINGS, merged)
        clear_pending()
    for key, value in merged.items():
        os.environ[ENV[key]] = value
    return merged