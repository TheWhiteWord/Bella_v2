#!/bin/bash
# Restart Bella: stop the running instance, start a fresh one.
# Usage: bella-restart.sh [APP_DIR]
set -euo pipefail

APP_DIR="${1:-${BELLA:-$HOME/bella-app}}"
LAUNCHER="$HOME/.local/bin/bella"
STATE_DIR="$HOME/.local/state/bella"
PIDFILE="$STATE_DIR/bella.pid"
LOG="$STATE_DIR/bella.log"

pid=""
if [ -f "$PIDFILE" ]; then
  pid=$(cat "$PIDFILE" 2>/dev/null || true)
  if [ -n "${pid:-}" ] && kill -0 "$pid" 2>/dev/null; then
    :
  else
    pid=""
  fi
fi
if [ -z "$pid" ]; then
  # Fall back to the engine process (no pidfile, e.g. started by hand).
  pid=$(pgrep -f "$APP_DIR/Bella/main.py" | head -n1 || true)
fi

if [ -n "$pid" ]; then
  kill -TERM "$pid" 2>/dev/null || true
  for _ in $(seq 1 50); do
    kill -0 "$pid" 2>/dev/null || break
    sleep 0.2
  done
fi

mkdir -p "$STATE_DIR"
setsid "$LAUNCHER" >>"$LOG" 2>&1 < /dev/null &