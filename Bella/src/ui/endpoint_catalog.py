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


def read_current() -> Catalog:
    """Configured values straight from .env (no network)."""
    try:
        from src.inference import config
        return Catalog(chat_model=config.chat_model(), tts_model=config.tts_model(),
                       tts_voice=config.tts_voice(), base_url=config.base_url())
    except Exception:
        return Catalog()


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
