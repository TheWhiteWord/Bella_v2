"""Follow the engine's trace file to learn the pipeline state (Qt-free).

The engine appends JSON lines to ``/tmp/bella_trace.jsonl`` (see
``src/utility/tracer.py``).  The UI process only *reads* that file, so the
engine needs no changes.  The tailer tolerates: a file that does not exist
yet, truncation (``tracer.reset()`` at engine start), half-written lines and
malformed JSON.
"""
from __future__ import annotations

import json
import os
from typing import List, Optional

DEFAULT_TRACE_FILE = "/tmp/bella_trace.jsonl"


def trace_path() -> str:
    return os.getenv("BELLA_TRACE_FILE", DEFAULT_TRACE_FILE)


def parse_trace_line(line: bytes | str) -> Optional[dict]:
    """Parse one JSONL line; return None for blank or malformed input."""
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="replace")
    line = line.strip()
    if not line:
        return None
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


class TraceTail:
    """Incrementally read new trace events and remember the latest state.

    ``state`` is the latest engine pipeline state (WARMUP/LISTENING/
    THINKING/SPEAKING); ``user_speaking`` tracks the recorder's VAD
    ``user_speech`` events (True while the user's voice is detected).
    """

    def __init__(self, path: Optional[str] = None):
        self.path = path or trace_path()
        self.state: Optional[str] = None
        self.user_speaking: bool = False
        self._pos = 0
        self._partial = b""

    def poll(self) -> List[dict]:
        """Return events appended since the last call (possibly empty)."""
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return []
        if size < self._pos:  # truncated / replaced: start over
            self._pos = 0
            self._partial = b""
            self.state = None
            self.user_speaking = False
        if size == self._pos:
            return []
        try:
            with open(self.path, "rb") as f:
                f.seek(self._pos)
                chunk = f.read()
        except OSError:
            return []
        self._pos += len(chunk)
        data = self._partial + chunk
        *lines, self._partial = data.split(b"\n")  # last piece may be incomplete
        events = []
        for raw in lines:
            event = parse_trace_line(raw)
            if event is None:
                continue
            events.append(event)
            if event.get("kind") == "state" and isinstance(event.get("state"), str):
                self.state = event["state"]
            elif event.get("kind") == "user_speech":
                self.user_speaking = bool(event.get("active", False))
        return events
