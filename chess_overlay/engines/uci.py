"""Cualquier motor UCI externo (Stockfish, Lc0, o nuestro propio agente vía uci_server)."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path
from typing import Sequence

import chess
import chess.engine

from .base import Analysis, Engine, Line

# En Windows, sin esto cada motor abre su propia ventana negra de consola cuando la app
# corre sin terminal (pythonw / acceso directo).
NO_WINDOW: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}


def popen_uci(command) -> chess.engine.SimpleEngine:
    return chess.engine.SimpleEngine.popen_uci(command, **NO_WINDOW)


class UciEngine(Engine):
    def __init__(self, command: str | Sequence[str], options: dict | None = None, name: str | None = None):
        self._engine = popen_uci(command)
        if options:
            self._engine.configure(options)
        self.name = name or self._engine.id.get("name", "uci")

    def analyse(self, board: chess.Board, movetime_ms: int = 300, multipv: int = 1) -> Analysis:
        multipv = max(1, min(multipv, board.legal_moves.count()))
        infos = self._engine.analyse(board, chess.engine.Limit(time=movetime_ms / 1000), multipv=multipv)
        if isinstance(infos, dict):
            infos = [infos]
        lines = [Line(i["pv"][0], i["score"], list(i["pv"])) for i in infos if i.get("pv")]
        depth = infos[0].get("depth") if infos else None
        return Analysis(lines, depth, self.name)

    def close(self) -> None:
        try:
            self._engine.quit()
        except chess.engine.EngineTerminatedError:
            pass


def find_stockfish() -> str | None:
    """Busca Stockfish en el PATH o en ./engines_bin/."""
    for name in ("stockfish", "stockfish.exe"):
        found = shutil.which(name)
        if found:
            return found
    local = Path(__file__).resolve().parents[2] / "engines_bin"
    if local.is_dir():
        for exe in sorted(local.rglob("stockfish*.exe")) + sorted(local.rglob("stockfish*")):
            if exe.is_file():
                return str(exe)
    return None
