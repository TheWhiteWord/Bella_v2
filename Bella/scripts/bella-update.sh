#!/bin/bash
# Update Bella from origin/main with a fast-forward only.
# Never rewrites local commits; refuses when a fast-forward is impossible.
# Usage: bella-update.sh [APP_DIR]
# Exit 0 = up to date or updated, 1 = refused.
set -euo pipefail

APP_DIR="${1:-${BELLA:-$HOME/bella-app}}"
cd "$APP_DIR"

before=$(git rev-parse HEAD)

if ! git pull --ff-only --quiet; then
  echo "Update refused: cannot fast-forward to origin/main." >&2
  echo "Your branch has local commits, or the update touches files you changed." >&2
  exit 1
fi

if [ "$(git rev-parse HEAD)" = "$before" ]; then
  echo "Already up to date."
  exit 0
fi

if ! git diff --quiet "$before" HEAD -- uv.lock; then
  uv sync --group dev
fi

echo "Updated to $(git rev-parse --short HEAD)."