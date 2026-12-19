#!/usr/bin/env bash
# Construye el paquete de Linux: ejecutable (PyInstaller) + install.sh, en build/ChessLens-<versión>-linux-x86_64.tar.gz
# Requisitos: el .venv del proyecto con pyinstaller, engines_bin/stockfish (Linux) y models/chesslens_best.onnx.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
version="$(sed -n 's/^#define AppVersion "\(.*\)"/\1/p' packaging/chesslens.iss)"
stockfish="$(find engines_bin -maxdepth 2 -type f -name 'stockfish*' ! -name '*.exe' | head -1)"
[ -n "$stockfish" ] || { echo "Falta engines_bin/stockfish (el de Linux)"; exit 1; }
[ -f models/chesslens_best.onnx ] || { echo "Falta models/chesslens_best.onnx"; exit 1; }

.venv/bin/python -m PyInstaller packaging/run_chesslens.py --name ChessLens --noconfirm --windowed --clean \
    --distpath build/dist --workpath build/work --specpath build \
    --add-data "$root/assets:assets" --add-data "$root/models/chesslens_best.onnx:models" \
    --add-binary "$root/$stockfish:engines_bin" \
    --exclude-module torch --exclude-module torchvision --exclude-module onnx --exclude-module onnxscript \
    --exclude-module onnx_ir --exclude-module matplotlib --exclude-module PySide6.QtWebEngineCore \
    --exclude-module PySide6.QtWebEngineWidgets --exclude-module PySide6.QtPdf --exclude-module tkinter \
    --exclude-module pytest --collect-submodules chess_overlay
# Archivos que la app no usa (en Linux el ffmpeg de OpenCV va enlazado: no se puede quitar)
rm -rf build/dist/ChessLens/_internal/PySide6/Qt/lib/libQt6WebEngine*

cp packaging/linux/install.sh packaging/linux/chesslens.desktop build/dist/ChessLens/
out="build/ChessLens-$version-linux-x86_64.tar.gz"
tar -C build/dist -czf "$out" ChessLens
echo "Listo: $out"
