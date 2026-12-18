"""Find the PulseAudio/PipeWire monitor source that carries Bella's voice.

Order of precedence (unchanged from the original visualizer):
1. ``BELLA_MONITOR_SOURCE`` if set and not ``auto``,
2. the ``.monitor`` source of ``BELLA_SINK`` (else the default sink),
3. the first ``.monitor`` source found.
"""
from __future__ import annotations

import os
import subprocess
from typing import Optional


def _pactl(*args: str) -> str:
    return subprocess.check_output(["pactl", *args], timeout=5).decode()


def detect_monitor_source(log=print) -> Optional[str]:
    explicit = os.environ.get("BELLA_MONITOR_SOURCE")
    if explicit and explicit != "auto":
        return explicit
    try:
        target_sink = os.environ.get("BELLA_SINK") or _pactl("get-default-sink").strip()
        sources = _pactl("list", "short", "sources")
    except (OSError, subprocess.SubprocessError) as e:
        log(f"[Visualizer] Auto-detection error: {e}")
        return None

    monitors = []
    for line in sources.splitlines():
        parts = line.split()
        if len(parts) >= 2 and ".monitor" in parts[1]:
            monitors.append(parts[1])
    for name in monitors:
        if target_sink and target_sink in name:
            log(f"[Visualizer] Found monitor for sink '{target_sink}': {name}")
            return name
    if monitors:
        log(f"[Visualizer] Sink '{target_sink}' monitor not found, falling back to: {monitors[0]}")
        return monitors[0]
    log("[Visualizer] No monitor sources found.")
    return None
