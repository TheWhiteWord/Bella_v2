"""Find the PulseAudio/PipeWire sources the visualizer taps.

``detect_monitor_source`` finds the monitor source that carries Bella's
voice (her output); ``detect_input_source`` finds a microphone source
(the user's input).  Monitor precedence (unchanged from the original
visualizer):
1. ``BELLA_MONITOR_SOURCE`` if set and not ``auto``,
2. the ``.monitor`` source of ``BELLA_SINK`` (else the default sink),
3. the first ``.monitor`` source found.

Mic precedence:
1. ``BELLA_MIC_SOURCE`` if set and not ``auto``,
2. the default source, if it is not a ``.monitor``,
3. the first non-monitor source found.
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


def detect_input_source(log=print) -> Optional[str]:
    """A PulseAudio source that is a microphone (not a .monitor), or None."""
    explicit = os.environ.get("BELLA_MIC_SOURCE")
    if explicit and explicit != "auto":
        return explicit
    try:
        default = _pactl("get-default-source").strip()
        sources = _pactl("list", "short", "sources")
    except (OSError, subprocess.SubprocessError) as e:
        log(f"[Visualizer] Mic auto-detection error: {e}")
        return None
    if default and ".monitor" not in default:
        log(f"[Visualizer] Mic: default source '{default}'")
        return default
    for line in sources.splitlines():
        parts = line.split()
        if len(parts) >= 2 and ".monitor" not in parts[1]:
            log(f"[Visualizer] Mic: default source is a monitor, using: {parts[1]}")
            return parts[1]
    log("[Visualizer] No microphone sources found.")
    return None
