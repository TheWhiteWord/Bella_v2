"""Session-only picks made in the panel, waiting for an engine restart (Qt-free).

The UI never writes these anywhere: they live in memory for the session and
are shown as "restart needed".  ``to_dict()`` is the hand-off contract for
whoever wires the backend later; it uses the engine's own names.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Dict, Optional

KINDS = ("chat_model", "voice", "persona")
LABELS = {"chat_model": "model", "voice": "voice", "persona": "persona"}


@dataclass(frozen=True)
class PendingChanges:
    chat_model: Optional[str] = None
    voice: Optional[str] = None
    persona: Optional[str] = None

    def with_choice(self, kind: str, value: Optional[str],
                    current: Optional[str]) -> "PendingChanges":
        """Record a pick; choosing the current value again clears it."""
        if kind not in KINDS:
            raise ValueError(f"unknown kind: {kind}")
        pending = None if (not value or value == current) else value
        return replace(self, **{kind: pending})

    @property
    def is_empty(self) -> bool:
        return not any(getattr(self, k) for k in KINDS)

    def describe(self) -> str:
        """Human text for the notice, e.g. ``model → a · voice → b``."""
        return " · ".join(f"{LABELS[k]} → {getattr(self, k)}"
                          for k in KINDS if getattr(self, k))

    def to_dict(self) -> Dict[str, str]:
        """Engine-side names: env vars for model/voice, profile name for persona."""
        out: Dict[str, str] = {}
        if self.chat_model:
            out["BELLA_CHAT_MODEL"] = self.chat_model
        if self.voice:
            out["BELLA_TTS_VOICE"] = self.voice
        if self.persona:
            out["profile"] = self.persona
        return out
