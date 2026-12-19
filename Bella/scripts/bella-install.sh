#!/bin/bash
# Install Bella: point the desktop at an app checkout.
# Usage: bella-install.sh [APP_DIR] [ICON]
#   APP_DIR  checkout to run (default: ~/bella-app, cloned if missing)
#   ICON     .svg/.png to install (default: Bella/assets/bella.png)
set -euo pipefail

APP_DIR="${1:-$HOME/bella-app}"
ICON="${2:-}"
REPO_URL="${BELLA_REPO:-git@github.com:TheWhiteWord/Bella_v2.git}"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
STATE_DIR="$HOME/.local/state/bella"
ICONS_DIR="$HOME/.local/share/icons/hicolor"

mkdir -p "$BIN_DIR" "$APPS_DIR" "$STATE_DIR" \
  "$ICONS_DIR/256x256/apps" "$ICONS_DIR/512x512/apps" "$ICONS_DIR/scalable/apps"

if [ ! -d "$APP_DIR/.git" ]; then
  git clone "$REPO_URL" "$APP_DIR"
fi

if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  ( cd "$APP_DIR" && uv sync --group dev )
fi

# Launcher records its own pid (exec keeps the pid) so updates can restart it.
cat > "$BIN_DIR/bella" <<EOF
#!/bin/sh
export BELLA="$APP_DIR"
mkdir -p "$STATE_DIR"
echo \$\$ > "$STATE_DIR/bella.pid"
exec "$APP_DIR/.venv/bin/python" "$APP_DIR/Bella/main.py" "\$@"
EOF
chmod +x "$BIN_DIR/bella"

cat > "$APPS_DIR/bella.desktop" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Bella
Comment=Realtime voice assistant with a live visualizer
Exec=$BIN_DIR/bella
Icon=bella
Terminal=false
Categories=AudioVideo;Network;
StartupNotify=false
EOF

if [ -z "$ICON" ] && [ -f "$APP_DIR/Bella/assets/bella.png" ]; then
  ICON="$APP_DIR/Bella/assets/bella.png"
fi

case "$ICON" in
  "") ;;
  *.svg) cp "$ICON" "$ICONS_DIR/scalable/apps/bella.svg" ;;
  *.png|*.PNG)
    cp "$ICON" "$ICONS_DIR/256x256/apps/bella.png"
    cp "$ICON" "$ICONS_DIR/512x512/apps/bella.png"
    ;;
  *) echo "Icon must be .svg or .png: $ICON" >&2; exit 1 ;;
esac

gtk-update-icon-cache -f -t "$ICONS_DIR" >/dev/null 2>&1 || true
update-desktop-database "$APPS_DIR" >/dev/null 2>&1 || true
echo "Installed Bella from $APP_DIR"