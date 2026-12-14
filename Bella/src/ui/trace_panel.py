#!/usr/bin/env python3
"""Live trace panel for Bella demo runs.

Reads the JSONL trace file the app writes (src/utility/tracer.py) and renders
a live view of the voice-chat pipeline: current state, the rolling event
stream with per-stage durations, and the last turn's timing breakdown.

Usage:
    python trace_panel.py [--file /tmp/bella_trace.jsonl]

The app opens this automatically with `python main.py --panel`; you can also
run it by hand in any terminal. Press q to quit.
"""
import argparse
import curses
import json
import os
import sys
import time
from collections import deque

# Make the project importable when run as a standalone script
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from src.utility.tracer import DEFAULT_TRACE_FILE

MAX_EVENTS = 400
POLL_SECONDS = 0.15


def read_new_events(path: str, position: int):
    """Read trace events appended since `position`.

    Returns (events, new_position). Handles the file being truncated by a
    fresh app run by restarting from the beginning.
    """
    events = []
    try:
        size = os.path.getsize(path)
    except OSError:
        return events, position
    if size < position:
        position = 0
    try:
        with open(path, "r") as f:
            f.seek(position)
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
            position = f.tell()
    except OSError:
        pass
    return events, position


def fmt_ms(ms):
    if ms is None:
        return "?"
    if ms >= 1000:
        return f"{ms / 1000:.2f}s"
    return f"{ms:.0f}ms"


def fmt_clock(t):
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def event_detail(ev):
    """One-line human summary of a trace event."""
    kind = ev.get("kind", "?")
    text = ev.get("text")
    text = f' "{text}"' if text else ""
    if kind == "state":
        return ev.get("state", "?")
    if kind == "recorder.clip":
        captured = ev.get("captured")
        return f"{ev.get('seconds')}s speech (trimmed from {captured}s)" if captured else f"{ev.get('seconds')}s"
    if kind == "stt.clip":
        return f"{fmt_ms(ev.get('ms'))}{text}"
    if kind == "chat":
        return f"{fmt_ms(ev.get('ms'))} [{ev.get('model', '?')}]{text}"
    if kind == "tts.chunk":
        parts = [fmt_ms(ev.get('ms'))]
        if ev.get("ttft_ms") is not None:
            parts.append(f"ttft {fmt_ms(ev.get('ttft_ms'))}")
        if ev.get("deltas") is not None:
            parts.append(f"{ev['deltas']} deltas")
        return " ".join(parts) + text
    if kind == "speaking":
        return (f"{fmt_ms(ev.get('ms'))} | turn total {fmt_ms(ev.get('total_ms'))}")
    extras = {k: v for k, v in ev.items() if k not in ("t", "kind", "text", "ms",
                                                       "model", "ttft_ms", "deltas",
                                                       "total_ms", "state")}
    if extras:
        return f"{fmt_ms(ev.get('ms'))} {extras}{text}"
    return f"{fmt_ms(ev.get('ms'))}{text}"


def last_turn_summary(events):
    """Timing breakdown of the most recent complete turn."""
    latest = {}
    for ev in events:
        latest[ev.get("kind")] = ev
    stt = latest.get("stt.clip", {}).get("ms")
    chat = latest.get("chat", {}).get("ms")
    speak = latest.get("speaking", {}).get("ms")
    total = latest.get("speaking", {}).get("total_ms")
    if not any(v is not None for v in (stt, chat, speak, total)):
        return None
    return (f"last turn: stt {fmt_ms(stt)} | think {fmt_ms(chat)} | "
            f"speak {fmt_ms(speak)} | total {fmt_ms(total)}")


def run(stdscr, path):
    curses.curs_set(0)
    stdscr.nodelay(True)

    events = deque(maxlen=MAX_EVENTS)
    position = 0
    state, state_t = "STARTING", time.time()

    while True:
        new_events, position = read_new_events(path, position)
        events.extend(new_events)
        for ev in new_events:
            if ev.get("kind") == "state":
                state, state_t = ev.get("state"), ev.get("t", time.time())

        stdscr.erase()
        height, width = stdscr.getmaxyx()
        now = time.time()

        # Header: current pipeline state and how long we have been in it
        header = f" BELLA  |  state: {state} ({now - state_t:.1f}s)  |  {time.strftime('%H:%M:%S')}"
        stdscr.addnstr(0, 0, header, width - 1, curses.A_REVERSE)

        # Last turn timing summary
        summary = last_turn_summary(events)
        if summary:
            stdscr.addnstr(1, 0, " " + summary, width - 1, curses.A_BOLD)

        # Event stream, newest first
        for row, ev in enumerate(reversed(events), start=3):
            if row >= height:
                break
            line = f" {fmt_clock(ev.get('t', 0))}  {ev.get('kind', '?'):<12} {event_detail(ev)}"
            stdscr.addnstr(row, 0, line, width - 1)

        footer_row = height - 1
        stdscr.addnstr(footer_row, 0, " q: quit", width - 1, curses.A_DIM)

        stdscr.refresh()

        key = stdscr.getch()
        if key == ord("q"):
            break
        time.sleep(POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description="Bella live trace panel")
    parser.add_argument("--file", default=os.getenv("BELLA_TRACE_FILE", DEFAULT_TRACE_FILE),
                        help="Trace file to follow (default: the app's)")
    args = parser.parse_args()

    if not os.path.exists(args.file):
        print(f"Waiting for trace file {args.file} - start the app to begin tracing.")
    try:
        curses.wrapper(run, args.file)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
