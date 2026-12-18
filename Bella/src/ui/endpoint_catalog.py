"""Fetch the chat models / TTS voices the endpoint offers, off the GUI thread.

The engine owns inference; the UI only *lists* what is available so the panel
can show it.  Calls are the engine's own async helpers
(``config.list_models`` / ``config.list_voices``) run in a short-lived thread
with its own event loop.  Every failure degrades to "just the configured
value" - the panel must work with the endpoint down.
"""
from __future__ import annotations

import asyncio
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import QObject, Signal

_BELLA_DIR = str(Path(__file__).resolve().parents[2])
if _BELLA_DIR not in sys.path:  # make `src.inference` importable when run as a script
    sys.path.insert(0, _BELLA_DIR)


@dataclass
class Catalog:
    chat_model: Optional[str] = None
    chat_models: List[str] = field(default_factory=list)
    tts_model: Optional[str] = None
    tts_voice: Optional[str] = None
    voices: List[str] = field(default_factory=list)
    base_url: str = ""
    reachable: bool = False
    profiles: List[str] = field(default_factory=list)   # persona names on disk
    active_profile: Optional[str] = None


def read_profiles(profiles_dir: Optional[Path] = None):
    """Persona names and the active one, read straight from the YAML files.

    Deliberately lenient (no catalog validation): the panel only lists names.
    Returns ``(names, active_name_or_None)``.
    """
    import yaml
    profiles_dir = profiles_dir or Path(_BELLA_DIR) / "src" / "config" / "profiles"
    names: List[str] = []
    active: Optional[str] = None
    for path in sorted(Path(profiles_dir).glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text())
        except Exception:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("name"), str):
            continue
        names.append(data["name"])
        if data.get("active") and active is None:
            active = data["name"]
    return names, active


def read_current() -> Catalog:
    """Configured values straight from .env and the profile files (no network)."""
    cat = Catalog()
    try:
        from src.inference import config
        cat = Catalog(chat_model=config.chat_model(), tts_model=config.tts_model(),
                      tts_voice=config.tts_voice(), base_url=config.base_url())
    except Exception:
        pass
    try:
        cat.profiles, cat.active_profile = read_profiles()
    except Exception:
        pass
    return cat


async def fetch_catalog() -> Catalog:
    cat = read_current()
    try:
        from src.inference import config
        cat.chat_models = await config.model_ids("chat")
        cat.reachable = bool(cat.chat_models)
        if cat.tts_model:
            cat.voices = await config.list_voices(cat.tts_model, "tts")
    except Exception:
        pass
    return cat


class CatalogLoader(QObject):
    """Runs :func:`fetch_catalog` in a thread; emits ``loaded`` on the GUI thread."""

    loaded = Signal(object)

    def refresh(self) -> None:
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            cat = asyncio.run(fetch_catalog())
        except Exception:
            cat = read_current()
        self.loaded.emit(cat)
