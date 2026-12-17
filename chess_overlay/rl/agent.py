"""El agente RL propio como motor de la app: red ONNX + MCTS, detrás de la misma interfaz
`Engine` que Stockfish. Solo necesita onnxruntime (no PyTorch)."""
from __future__ import annotations

import time
from pathlib import Path

import chess
import chess.engine
import numpy as np

from ..engines.base import Analysis, Engine, Line
from . import mcts
from .encoding import encode, masked_policy, value_to_cp

MODELS_DIR = Path(__file__).resolve().parents[2] / "models"


def default_model() -> Path | None:
    best = MODELS_DIR / "chesslens_best.onnx"
    if best.exists():
        return best
    found = sorted(MODELS_DIR.glob("*.onnx"))
    return found[-1] if found else None


class OnnxEvaluator:
    def __init__(self, path: Path, threads: int = 4):
        import onnxruntime as ort
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads
        providers = [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in ort.get_available_providers()]
        self.sess = ort.InferenceSession(str(path), opts, providers=providers)

    def __call__(self, boards: list[chess.Board]):
        x = np.stack([encode(b) for b in boards]).astype(np.float32)
        logits, values = self.sess.run(None, {"planes": x})
        return [masked_policy(l, b) for l, b in zip(logits, boards)], values.reshape(-1)


class RLAgentEngine(Engine):
    name = "ChessLens RL"

    def __init__(self, model_path: Path | str | None = None, max_sims: int = 4000, leaves: int = 8,
                 threads: int = 4):
        path = Path(model_path) if model_path else default_model()
        if path is None or not path.exists():
            raise FileNotFoundError("No hay modelo del agente RL en ./models (entrénalo o descarga la release).")
        self.model_path = path
        self.evaluator = OnnxEvaluator(path, threads)
        self.max_sims = max_sims
        self.leaves = leaves
        self.last_sims = 0

    def analyse(self, board: chess.Board, movetime_ms: int = 300, multipv: int = 1) -> Analysis:
        tree = mcts.Tree(board)
        end = time.perf_counter() + movetime_ms / 1000
        mcts.run([tree], self.max_sims, self.evaluator, leaves_per_tree=self.leaves,
                 deadline=lambda: time.perf_counter() > end)
        self.last_sims = int(tree.root.N.sum()) if tree.root.expanded else 0
        lines = []
        for move, q, pv in mcts.best_lines(tree, max(1, multipv)):
            cp = value_to_cp(q)
            score = chess.engine.PovScore(chess.engine.Cp(cp), board.turn)
            lines.append(Line(move, score, pv))
        if not lines:  # sin búsqueda (p. ej. tiempo 0): usar la política directa
            (moves, p), v = self.evaluator([board])[0][0], self.evaluator([board])[1][0]
            m = moves[int(np.argmax(p))]
            lines = [Line(m, chess.engine.PovScore(chess.engine.Cp(value_to_cp(float(v))), board.turn), [m])]
        return Analysis(lines, None, f"{self.name} ({self.last_sims} sims)")
