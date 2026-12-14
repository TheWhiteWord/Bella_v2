"""Lightweight event tracer for demo/dev runs.

Records what the voice-chat pipeline is doing, with timestamps, to a JSONL
file that the trace panel (src/ui/trace_panel.py) renders live. Costs one
small append per event; set BELLA_TRACE=0 to disable writes entirely.

Each line is one JSON object:
    {"t": <unix seconds>, "kind": "<event kind>", ...fields}

Turn/stage durations are measured by the callers (main.py, the inference
clients) and attached as fields; the panel derives the rest.
"""
import json
import os
import threading
import time

DEFAULT_TRACE_FILE = "/tmp/bella_trace.jsonl"


class Tracer:
    def __init__(self, path: str = None):
        self.path = path or os.getenv("BELLA_TRACE_FILE", DEFAULT_TRACE_FILE)
        self.enabled = os.getenv("BELLA_TRACE", "1") != "0"
        self._lock = threading.Lock()

    def reset(self) -> None:
        """Start a fresh trace file for this run."""
        if not self.enabled:
            return
        try:
            with open(self.path, "w"):
                pass
        except OSError:
            self.enabled = False

    def event(self, kind: str, **fields) -> None:
        """Append one trace event. Silently no-ops when disabled or the
        trace file is not writable — tracing must never break the app."""
        if not self.enabled:
            return
        record = {"t": round(time.time(), 3), "kind": kind}
        record.update(fields)
        try:
            line = json.dumps(record, ensure_ascii=False)
            with self._lock:
                with open(self.path, "a") as f:
                    f.write(line + "\n")
        except OSError:
            pass

    def timed(self, kind: str, started: float, **fields) -> None:
        """Convenience: emit an event carrying the elapsed time of a stage
        that started at `started` (a time.perf_counter() value)."""
        self.event(kind, ms=round((time.perf_counter() - started) * 1000), **fields)


# Singleton used across the app
tracer = Tracer()
