"""Fábrica de motores. Especificación en texto para poder cambiarlo desde la CLI:

- "stockfish"            -> Stockfish encontrado en PATH o en ./engines_bin
- "minimax"              -> motor Python de respaldo
- "uci:<comando>"        -> cualquier ejecutable UCI (p. ej. lc0, o nuestro agente RL)
- "auto"                 -> Stockfish si existe, si no minimax
- "rl" / "rl:<modelo>"   -> agente RL propio (red ONNX + MCTS), por defecto models/chesslens_best.onnx
"""
from __future__ import annotations

import shlex
import sys

from .base import Analysis, Engine, Line, expected_points


def make_engine(spec: str = "auto", threads: int = 4, hash_mb: int = 256) -> Engine:
    from .minimax import MinimaxEngine
    from .uci import UciEngine, find_stockfish

    if spec in ("auto", "stockfish"):
        path = find_stockfish()
        if path:
            return UciEngine(path, {"Threads": threads, "Hash": hash_mb}, name="Stockfish")
        if spec == "stockfish":
            install = "winget install stockfish" if sys.platform == "win32" else "sudo apt install stockfish"
            raise FileNotFoundError(
                f"No encontré Stockfish. Instálalo ({install}) o copia el ejecutable en ./engines_bin/"
            )
        return MinimaxEngine()
    if spec == "minimax":
        return MinimaxEngine()
    if spec == "rl" or spec.startswith("rl:"):
        from pathlib import Path
        from ..rl.agent import RLAgentEngine, default_model
        path = Path(spec[3:].strip('"')) if spec.startswith("rl:") else default_model()
        if path is None or not path.exists():
            raise FileNotFoundError("No hay modelo del agente RL en ./models (entrénalo o descarga chesslens_best.onnx de la release).")
        return RLAgentEngine(path)
    if spec.startswith("uci:"):
        # posix=False respeta las rutas de Windows con "\"; luego quitamos las comillas.
        return UciEngine([t.strip('"') for t in shlex.split(spec[4:], posix=False)])
    raise ValueError(f"Motor desconocido: {spec}")


__all__ = ["Analysis", "Engine", "Line", "expected_points", "make_engine"]
