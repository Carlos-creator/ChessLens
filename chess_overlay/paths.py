"""Rutas de la app.

- Recursos de solo lectura (Stockfish, modelo, íconos, libros): junto al código, o dentro del
  ejecutable cuando se instala con el instalador de Windows.
- Datos del usuario (calibración, partidas, reportes): en la carpeta del proyecto al correr desde
  el código; cuando está instalada, en %LOCALAPPDATA%\\ChessLens (Windows, Archivos de programa no se
  puede escribir) o en ~/.local/share/ChessLens (Linux).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)

if FROZEN:
    APP_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    if sys.platform == "win32":
        DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ChessLens"
    else:
        DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "ChessLens"
else:
    APP_DIR = Path(__file__).resolve().parents[1]
    DATA_DIR = APP_DIR

DATA_DIR.mkdir(parents=True, exist_ok=True)
