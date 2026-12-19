#!/usr/bin/env bash
# Instala ChessLens para el usuario actual (sin sudo): ~/.local/opt/ChessLens + acceso en el menú.
#   ./install.sh             instalar o actualizar
#   ./install.sh --uninstall desinstalar (tus partidas y calibración en ~/.local/share/ChessLens se quedan)
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
dest="$HOME/.local/opt/ChessLens"
apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
icons="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"

if [ "${1:-}" = "--uninstall" ]; then
    rm -rf "$dest" "$apps/chesslens.desktop" "$icons/chesslens.png" "$HOME/.local/bin/chesslens"
    echo "ChessLens desinstalado."
    exit 0
fi

if [ "$here" != "$dest" ]; then
    rm -rf "$dest"
    mkdir -p "$(dirname "$dest")"
    cp -a "$here" "$dest"
fi
mkdir -p "$apps" "$icons" "$HOME/.local/bin"
cp "$dest/_internal/assets/chesslens.png" "$icons/chesslens.png"
sed "s|@DEST@|$dest|g" "$dest/chesslens.desktop" > "$apps/chesslens.desktop"
ln -sf "$dest/ChessLens" "$HOME/.local/bin/chesslens"
update-desktop-database "$apps" 2>/dev/null || true

echo "ChessLens instalado. Ábrelo desde el menú o con: chesslens"
if [ -n "${WAYLAND_DISPLAY:-}" ] && ! command -v gst-launch-1.0 >/dev/null; then
    echo "Para capturar la pantalla en Wayland falta GStreamer:"
    echo "  sudo apt install gstreamer1.0-tools gstreamer1.0-pipewire"
fi
