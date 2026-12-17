"""Motor de respaldo en Python puro: negamax alfa-beta + quiescencia + tablas PST.

No pretende ser fuerte (≈1200-1400 Elo). Sirve para:
- que el pipeline funcione sin Stockfish instalado,
- ser la línea base "clásica" contra la que comparar el agente RL propio.
"""
from __future__ import annotations

import time

import chess
import chess.engine

from .base import Analysis, Engine, Line

VALUES = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330, chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}

# Tablas pieza-casilla (perspectiva blancas, a8..h1 fila por fila como se leen).
_PST_TXT = {
    chess.PAWN: """
 0  0  0  0  0  0  0  0
50 50 50 50 50 50 50 50
10 10 20 30 30 20 10 10
 5  5 10 25 25 10  5  5
 0  0  0 20 20  0  0  0
 5 -5-10  0  0-10 -5  5
 5 10 10-20-20 10 10  5
 0  0  0  0  0  0  0  0""",
    chess.KNIGHT: """
-50-40-30-30-30-30-40-50
-40-20  0  0  0  0-20-40
-30  0 10 15 15 10  0-30
-30  5 15 20 20 15  5-30
-30  0 15 20 20 15  0-30
-30  5 10 15 15 10  5-30
-40-20  0  5  5  0-20-40
-50-40-30-30-30-30-40-50""",
    chess.BISHOP: """
-20-10-10-10-10-10-10-20
-10  0  0  0  0  0  0-10
-10  0  5 10 10  5  0-10
-10  5  5 10 10  5  5-10
-10  0 10 10 10 10  0-10
-10 10 10 10 10 10 10-10
-10  5  0  0  0  0  5-10
-20-10-10-10-10-10-10-20""",
    chess.ROOK: """
 0  0  0  0  0  0  0  0
 5 10 10 10 10 10 10  5
-5  0  0  0  0  0  0 -5
-5  0  0  0  0  0  0 -5
-5  0  0  0  0  0  0 -5
-5  0  0  0  0  0  0 -5
-5  0  0  0  0  0  0 -5
 0  0  0  5  5  0  0  0""",
    chess.QUEEN: """
-20-10-10 -5 -5-10-10-20
-10  0  0  0  0  0  0-10
-10  0  5  5  5  5  0-10
 -5  0  5  5  5  5  0 -5
  0  0  5  5  5  5  0 -5
-10  5  5  5  5  5  0-10
-10  0  5  0  0  0  0-10
-20-10-10 -5 -5-10-10-20""",
    chess.KING: """
-30-40-40-50-50-40-40-30
-30-40-40-50-50-40-40-30
-30-40-40-50-50-40-40-30
-30-40-40-50-50-40-40-30
-20-30-30-40-40-30-30-20
-10-20-20-20-20-20-20-10
 20 20  0  0  0  0 20 20
 20 30 10  0  0 10 30 20""",
}


def _parse_pst(txt: str) -> list[int]:
    nums: list[int] = []
    for row in txt.strip("\n").splitlines():
        row = row.replace("-", " -")
        nums.extend(int(t) for t in row.split())
    assert len(nums) == 64, len(nums)
    # Texto: a8..h8, a7..h7, ... -> índice python-chess (a1=0)
    table = [0] * 64
    for i, v in enumerate(nums):
        rank = 7 - i // 8
        table[chess.square(i % 8, rank)] = v
    return table


PST = {pt: _parse_pst(t) for pt, t in _PST_TXT.items()}
MATE = 100_000


def evaluate(board: chess.Board) -> int:
    """Evaluación estática desde el punto de vista del bando que mueve."""
    score = 0
    for sq, piece in board.piece_map().items():
        idx = sq if piece.color == chess.WHITE else chess.square_mirror(sq)
        v = VALUES[piece.piece_type] + PST[piece.piece_type][idx]
        score += v if piece.color == chess.WHITE else -v
    return score if board.turn == chess.WHITE else -score


class _Timeout(Exception):
    pass


class MinimaxEngine(Engine):
    name = "minimax-py"

    def __init__(self, max_depth: int = 4):
        self.max_depth = max_depth
        self._deadline = 0.0
        self._nodes = 0

    # --- búsqueda -----------------------------------------------------------
    def _ordered(self, board: chess.Board):
        def key(m: chess.Move) -> int:
            if board.is_capture(m):
                victim = board.piece_type_at(m.to_square) or chess.PAWN
                attacker = board.piece_type_at(m.from_square) or chess.PAWN
                return -(10 * VALUES[victim] - VALUES[attacker]) - 10_000
            return -900 if m.promotion else 0
        return sorted(board.legal_moves, key=key)

    def _check_time(self):
        self._nodes += 1
        if self._nodes & 1023 == 0 and time.perf_counter() > self._deadline:
            raise _Timeout

    def _quiesce(self, board: chess.Board, alpha: int, beta: int) -> int:
        self._check_time()
        stand = evaluate(board)
        if stand >= beta:
            return beta
        alpha = max(alpha, stand)
        for m in self._ordered(board):
            if not board.is_capture(m):
                continue
            board.push(m)
            score = -self._quiesce(board, -beta, -alpha)
            board.pop()
            if score >= beta:
                return beta
            alpha = max(alpha, score)
        return alpha

    def _negamax(self, board: chess.Board, depth: int, alpha: int, beta: int, ply: int) -> int:
        self._check_time()
        if board.is_checkmate():
            return -MATE + ply
        if board.is_stalemate() or board.is_insufficient_material() or board.can_claim_draw():
            return 0
        if depth == 0:
            return self._quiesce(board, alpha, beta)
        best = -MATE
        for m in self._ordered(board):
            board.push(m)
            score = -self._negamax(board, depth - 1, -beta, -alpha, ply + 1)
            board.pop()
            best = max(best, score)
            alpha = max(alpha, score)
            if alpha >= beta:
                break
        return best

    def _root(self, board: chess.Board, depth: int, multipv: int) -> list[tuple[int, chess.Move]]:
        """Puntúa las jugadas raíz. Las `multipv` mejores con ventana completa (exactas)."""
        scored: list[tuple[int, chess.Move]] = []
        alpha = -MATE
        for m in self._ordered(board):
            board.push(m)
            # Ventana completa mientras no tengamos `multipv` jugadas; luego ventana nula.
            floor = sorted((s for s, _ in scored), reverse=True)[multipv - 1] if len(scored) >= multipv else -MATE
            score = -self._negamax(board, depth - 1, -MATE, -floor + 1 if floor > -MATE else MATE, 1)
            board.pop()
            scored.append((score, m))
            alpha = max(alpha, score)
        scored.sort(key=lambda t: t[0], reverse=True)
        return scored

    @staticmethod
    def _to_pov(score: int, color: chess.Color) -> chess.engine.PovScore:
        if abs(score) > MATE - 1000:
            plies = MATE - abs(score)
            moves = (plies + 1) // 2
            s = chess.engine.Mate(moves if score > 0 else -moves)
        else:
            s = chess.engine.Cp(score)
        return chess.engine.PovScore(s, color)

    def stop(self) -> None:
        self._deadline = 0.0

    def analyse(self, board: chess.Board, movetime_ms: int = 300, multipv: int = 1) -> Analysis:
        board = board.copy()
        legal = list(board.legal_moves)
        if not legal:
            raise ValueError("Posición sin jugadas legales")
        self._deadline = time.perf_counter() + movetime_ms / 1000
        self._nodes = 0
        result = [(0, self._ordered(board)[0])]
        reached = 0
        for depth in range(1, self.max_depth + 1):
            try:
                result = self._root(board, depth, multipv)
                reached = depth
            except _Timeout:
                break
            if abs(result[0][0]) > MATE - 1000:
                break
        lines = [Line(m, self._to_pov(s, board.turn), [m]) for s, m in result[:multipv]]
        return Analysis(lines, reached, self.name)
