"""Unsaved picks made in the panel (Qt-free).

They live in memory until the panel applies them; applying writes them to
the committed settings (settings_store).  Choosing the current value again
clears the pick.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional

KINDS = ("chat_model", "voice", "persona")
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
