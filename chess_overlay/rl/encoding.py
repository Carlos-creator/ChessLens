"""Codificación tablero -> tensor y jugada <-> índice (compartida por entrenamiento y la app).

La red siempre ve la posición desde el bando que mueve ("nosotros" abajo): si juegan las
negras, se espeja el tablero. Así aprende una sola vez cada patrón.

Planos (18 x 8 x 8):
  0-5   nuestras piezas  P N B R Q K
  6-11  piezas rivales   P N B R Q K
  12-15 enroques: nuestro corto, nuestro largo, rival corto, rival largo
  16    casilla de captura al paso
  17    regla de 50 jugadas (halfmove/100)

Política: 4096 = origen*64 + destino (perspectiva del que mueve). Las promociones a dama
usan el mismo índice; las subpromociones (muy raras) se tratan con prior mínimo.
"""
from __future__ import annotations

import chess
import numpy as np

N_PLANES = 18
N_MOVES = 4096
PIECES = [chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN, chess.KING]


def _oriented(board: chess.Board) -> chess.Board:
    return board if board.turn == chess.WHITE else board.mirror()


def encode(board: chess.Board) -> np.ndarray:
    b = _oriented(board)
    x = np.zeros((N_PLANES, 64), np.float32)
    for i, pt in enumerate(PIECES):
        for sq in b.pieces(pt, chess.WHITE):
            x[i, sq] = 1
        for sq in b.pieces(pt, chess.BLACK):
            x[6 + i, sq] = 1
    x[12, :] = b.has_kingside_castling_rights(chess.WHITE)
    x[13, :] = b.has_queenside_castling_rights(chess.WHITE)
    x[14, :] = b.has_kingside_castling_rights(chess.BLACK)
    x[15, :] = b.has_queenside_castling_rights(chess.BLACK)
    if b.ep_square is not None and b.has_legal_en_passant():
        x[16, b.ep_square] = 1
    x[17, :] = min(b.halfmove_clock, 100) / 100.0
    return x.reshape(N_PLANES, 8, 8)


def move_index(move: chess.Move, turn: chess.Color) -> int:
    f, t = move.from_square, move.to_square
    if turn == chess.BLACK:
        f, t = chess.square_mirror(f), chess.square_mirror(t)
    return f * 64 + t


def legal_indices(board: chess.Board) -> tuple[list[chess.Move], np.ndarray]:
    """Jugadas legales y sus índices de política (subpromociones marcadas con -1)."""
    moves = list(board.legal_moves)
    idx = np.array([move_index(m, board.turn) if m.promotion in (None, chess.QUEEN) else -1 for m in moves],
                   np.int64)
    return moves, idx


def masked_policy(logits: np.ndarray, board: chess.Board) -> tuple[list[chess.Move], np.ndarray]:
    """Softmax de la política restringida a las jugadas legales."""
    moves, idx = legal_indices(board)
    sel = np.where(idx >= 0, logits[np.maximum(idx, 0)], -1e9)
    sel = sel - sel.max()
    p = np.exp(sel)
    p = np.where(idx >= 0, p, 1e-6)
    return moves, p / p.sum()


def value_to_cp(v: float) -> int:
    """Valor de la red (-1..1, del que mueve) a centipeones aproximados (inverso del modelo
    de Lichess), para mostrarlo en la barra de evaluación."""
    p = min(max((v + 1) / 2, 1e-4), 1 - 1e-4)
    return int(round(np.log(p / (1 - p)) / 0.00368208))
