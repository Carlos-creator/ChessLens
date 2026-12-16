"""MCTS con PUCT (estilo AlphaZero), en NumPy puro.

Sirve para varias partidas a la vez: en cada paso se elige una hoja por árbol (con
"virtual loss" para poder pedir varias hojas por árbol) y todas se evalúan en UN lote en
la GPU/ONNX. Así el self-play aprovecha la 3090 aunque el árbol esté en Python.

Convención de valores: el valor de un nodo es desde el punto de vista del bando que mueve
en ese nodo. Las estadísticas de una arista (padre -> hijo) se guardan desde el punto de
vista del padre.
"""
from __future__ import annotations

import math
from typing import Callable

import chess
import numpy as np

# evaluator(boards) -> (lista de (jugadas, priors), array de valores)
Evaluator = Callable[[list[chess.Board]], tuple[list[tuple[list[chess.Move], np.ndarray]], np.ndarray]]


class Node:
    __slots__ = ("moves", "P", "N", "W", "VL", "children", "terminal", "value")

    def __init__(self):
        self.moves: list[chess.Move] | None = None
        self.P = self.N = self.W = self.VL = None
        self.children: dict[int, "Node"] = {}
        self.terminal: float | None = None
        self.value = 0.0

    @property
    def expanded(self) -> bool:
        return self.moves is not None

    def expand(self, moves: list[chess.Move], priors: np.ndarray, value: float):
        self.moves = moves
        self.P = priors.astype(np.float32)
        self.N = np.zeros(len(moves), np.float32)
        self.W = np.zeros(len(moves), np.float32)
        self.VL = np.zeros(len(moves), np.float32)
        self.value = value

    def select(self, c_puct: float, fpu: float) -> int:
        n_total = self.N.sum() + self.VL.sum()
        parent_q = (self.W.sum() / self.N.sum()) if self.N.sum() > 0 else self.value
        n = self.N + self.VL
        q = np.where(n > 0, (self.W - self.VL) / np.maximum(n, 1), parent_q - fpu)
        u = c_puct * self.P * math.sqrt(n_total + 1) / (1 + n)
        return int(np.argmax(q + u))


def _terminal_value(board: chess.Board) -> float | None:
    if board.is_checkmate():
        return -1.0  # el que mueve está mateado
    # Dentro del árbol basta una repetición para valorar como tablas (más barato que
    # can_claim_draw y evita que la búsqueda dé vueltas).
    if board.is_stalemate() or board.is_insufficient_material() or board.halfmove_clock >= 100 \
            or board.is_repetition(2):
        return 0.0
    return None


class Tree:
    def __init__(self, board: chess.Board):
        self.board = board.copy()
        self.root = Node()

    def add_noise(self, alpha: float = 0.3, frac: float = 0.25, rng=np.random):
        if self.root.expanded and len(self.root.moves) > 1:
            noise = rng.dirichlet([alpha] * len(self.root.moves))
            self.root.P = (1 - frac) * self.root.P + frac * noise

    def visits(self) -> np.ndarray:
        return self.root.N.copy()

    def advance(self, move: chess.Move) -> None:
        """Reutiliza el subárbol de la jugada hecha."""
        if self.root.expanded and move in self.root.moves:
            i = self.root.moves.index(move)
            self.root = self.root.children.get(i, Node())
        else:
            self.root = Node()
        self.board.push(move)


def run(trees: list[Tree], sims: int, evaluator: Evaluator, c_puct: float = 1.8, fpu: float = 0.3,
        leaves_per_tree: int = 1, deadline: Callable[[], bool] | None = None) -> None:
    """Corre `sims` simulaciones por árbol, evaluando en lotes."""
    # Expandir raíces si hace falta.
    # En la raíz solo cuentan los finales reales (una repetición en la raíz no termina la partida).
    pending = [t for t in trees if not t.root.expanded and not t.board.is_game_over()]
    if pending:
        pri, vals = evaluator([t.board for t in pending])
        for t, (mv, p), v in zip(pending, pri, vals):
            t.root.expand(mv, p, float(v))
    done = 0
    while done < sims:
        if deadline is not None and deadline():
            break
        batch_boards, batch_paths = [], []
        for t in trees:
            if not t.root.expanded:
                continue
            for _ in range(leaves_per_tree):
                node, board, path = t.root, t.board.copy(), []
                while True:
                    if node.terminal is not None or not node.expanded:
                        break
                    i = node.select(c_puct, fpu)
                    node.VL[i] += 1
                    path.append((node, i))
                    board.push(node.moves[i])
                    child = node.children.get(i)
                    if child is None:
                        child = node.children[i] = Node()
                        child.terminal = _terminal_value(board)
                    node = child
                if node.terminal is not None:
                    _backup(path, node.terminal)
                elif not path and node.expanded:
                    pass
                else:
                    batch_boards.append(board)
                    batch_paths.append((path, node))
        if batch_boards:
            pri, vals = evaluator(batch_boards)
            for (path, node), (mv, p), v in zip(batch_paths, pri, vals):
                if not node.expanded:
                    node.expand(mv, p, float(v))
                _backup(path, float(v))
        done += leaves_per_tree


def _backup(path: list[tuple[Node, int]], leaf_value: float) -> None:
    v = leaf_value
    for node, i in reversed(path):
        v = -v  # perspectiva del padre
        node.VL[i] = max(0.0, node.VL[i] - 1)
        node.N[i] += 1
        node.W[i] += v


def best_lines(tree: Tree, k: int = 2) -> list[tuple[chess.Move, float, list[chess.Move]]]:
    """Las k jugadas más visitadas: (jugada, Q desde el que mueve en la raíz, variante)."""
    root = tree.root
    if not root.expanded:
        return []
    order = np.argsort(-root.N)[:k]
    out = []
    for i in order:
        q = float(root.W[i] / root.N[i]) if root.N[i] > 0 else -1.0
        pv = [root.moves[i]]
        node = root.children.get(int(i))
        while node is not None and node.expanded and node.N.sum() > 0 and len(pv) < 8:
            j = int(np.argmax(node.N))
            pv.append(node.moves[j])
            node = node.children.get(j)
        out.append((root.moves[i], q, pv))
    return out
