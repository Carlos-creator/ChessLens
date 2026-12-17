"""Clasificación de una jugada a partir de dos análisis del motor (antes y después).

Reutiliza los análisis que el pipeline en vivo ya hace para sugerir jugadas, así que
clasificar la última jugada no cuesta llamadas extra al motor.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import chess
import chess.engine

from ..engines.base import Analysis, Line, expected_points
from . import motifs
from .book import OpeningBook
from .classes import EP_THRESHOLDS, MoveClass

EPS = 0.001


@dataclass
class MoveReview:
    ply: int                      # 1 = primera jugada de las blancas
    color: chess.Color
    move: chess.Move
    san: str
    cls: MoveClass
    ep_before: float              # puntos esperados del que mueve con la mejor jugada
    ep_after: float               # puntos esperados del que mueve tras la jugada real
    best_move: chess.Move | None
    best_san: str | None
    best_pv_san: list[str] = field(default_factory=list)
    score_after_white: chess.engine.PovScore | None = None
    motifs: set[str] = field(default_factory=set)
    comment: str = ""

    @property
    def ep_loss(self) -> float:
        return max(0.0, self.ep_before - self.ep_after)

    @property
    def move_number(self) -> int:
        return (self.ply + 1) // 2

    @property
    def accuracy(self) -> float:
        """Precisión de la jugada (fórmula de Lichess sobre % de victoria)."""
        import math
        loss = self.ep_loss * 100
        return max(0.0, min(100.0, 103.1668 * math.exp(-0.04354 * loss) - 3.1669))


def terminal_analysis(board: chess.Board) -> Analysis:
    """Análisis sintético para posiciones terminales (mate, ahogado, etc.)."""
    outcome = board.outcome(claim_draw=True)
    if outcome is None or outcome.winner is None:
        score = chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE)
    else:
        score = chess.engine.PovScore(chess.engine.MateGiven, outcome.winner)
    return Analysis([Line(chess.Move.null(), score, [])], 0, "terminal")


def _san_line(board: chess.Board, moves: list[chess.Move], limit: int = 6) -> list[str]:
    b = board.copy(stack=False)
    out = []
    for m in moves[:limit]:
        if m not in b.legal_moves:
            break
        out.append(b.san(m))
        b.push(m)
    return out


def classify_move(
    board: chess.Board,
    move: chess.Move,
    before: Analysis,
    after: Analysis,
    prev: MoveReview | None = None,
    book: OpeningBook | None = None,
) -> MoveReview:
    """`board` es la posición ANTES de la jugada (con su historial si se quiere recaptura)."""
    mover = board.turn
    san = board.san(move)
    best = before.best
    ep_best = best.expected_points(mover)
    ep_played = expected_points(after.best.score, mover)
    # Si la jugada real es exactamente la mejor, usa la evaluación de la línea principal
    # (evita ruido entre dos búsquedas distintas).
    if move == best.move:
        ep_played = ep_best
    loss = max(0.0, ep_best - ep_played)

    # Mejor alternativa distinta a la jugada real (para Genial/Brillante).
    alt = next((l for l in before.lines if l.move != move), None)
    ep_alt = alt.expected_points(mover) if alt else None

    review = MoveReview(
        ply=board.ply() + 1, color=mover, move=move, san=san, cls=MoveClass.GOOD,
        ep_before=ep_best, ep_after=ep_played, best_move=best.move,
        best_san=board.san(best.move) if best.move in board.legal_moves else None,
        best_pv_san=_san_line(board, best.pv),
        score_after_white=after.best.score,
    )

    # 1) Forzada y Libro no dependen de la evaluación.
    if board.legal_moves.count() == 1:
        review.cls = MoveClass.FORCED
        return review
    if book is not None and book.is_book(board, move):
        review.cls = MoveClass.BOOK
        return review

    # 2) Clase base por puntos esperados perdidos. Dar mate siempre es la mejor.
    if board.gives_check(move) and _is_mate(board, move):
        review.cls = MoveClass.BEST
        return review
    if move == best.move or loss <= EPS:
        base = MoveClass.BEST
    else:
        base = next(c for limit, c in EP_THRESHOLDS if loss <= limit)
    review.cls = base

    kinds = motifs.tactical_kind(board, move)
    review.motifs = kinds

    # 3) Brillante: sacrificio bueno, sin quedar mal y sin estar ya ganando de todas formas.
    if loss <= 0.02 and "sacrificio" in kinds and ep_played >= 0.5 and (ep_alt is None or ep_alt < 0.90):
        review.cls = MoveClass.BRILLIANT
        return review

    # 4) Genial: la única buena, o la que cambia el resultado tras un error rival.
    if loss <= 0.02 and ep_alt is not None:
        only_move = ep_played - ep_alt >= 0.15
        punished = (prev is not None and prev.cls in (MoveClass.MISTAKE, MoveClass.BLUNDER)
                    and ep_played >= 0.75 and ep_played - ep_alt >= 0.10)
        if only_move or punished:
            review.cls = MoveClass.GREAT
            return review

    # 5) Omisión: el rival se equivocó, había ventaja decisiva y no la aprovechaste.
    if (base in (MoveClass.INACCURACY, MoveClass.MISTAKE, MoveClass.BLUNDER)
            and prev is not None and prev.cls in (MoveClass.MISTAKE, MoveClass.BLUNDER, MoveClass.MISS)
            and ep_best >= 0.75 and ep_played < 0.65):
        review.cls = MoveClass.MISS
        return review

    # 6) Engañosa: Buena o Imprecisión que es sacrificio/amenaza táctica, deja al rival en
    #    un aprieto (una sola respuesta buena) y la mejor jugada no es del mismo tipo.
    if base in (MoveClass.GOOD, MoveClass.INACCURACY):
        threat = kinds & {"sacrificio", "horquilla", "amenaza_mate"}
        if threat and not motifs.is_retreat(board, move) and not motifs.is_simple_recapture(board, move):
            best_kinds = motifs.tactical_kind(board, best.move) if best.move in board.legal_moves else set()
            hard_spot = _reply_is_narrow(after, not mover)
            if not (threat & best_kinds) and hard_spot:
                review.cls = MoveClass.TRICKY
                return review

    return review


def _is_mate(board: chess.Board, move: chess.Move) -> bool:
    b = board.copy(stack=False)
    b.push(move)
    return b.is_checkmate()


def _reply_is_narrow(after: Analysis, replier: chess.Color, gap: float = 0.10) -> bool:
    """¿El rival tiene una sola respuesta buena? (diferencia entre su 1ª y 2ª opción)."""
    if len(after.lines) < 2:
        return len(after.lines) == 1  # una única jugada legal también es un aprieto
    return after.lines[0].expected_points(replier) - after.lines[1].expected_points(replier) >= gap


def find_brilliant(board: chess.Board, analysis) -> "Line | None":
    """Entre las líneas del motor, una jugada que sería Brillante con los mismos criterios del
    análisis: un sacrificio que no pierde nada frente a la mejor (≤ 2 % de puntos esperados),
    deja bien al que mueve (≥ 50 %) y no es una posición ya ganada de cualquier forma."""
    if not analysis or not analysis.lines:
        return None
    mover = board.turn
    ep_best = analysis.best.expected_points(mover)
    for line in analysis.lines:
        if line.move is None or line.move not in board.legal_moves:
            continue
        ep = line.expected_points(mover)
        if ep_best - ep > 0.02 or ep < 0.5:
            continue
        others = [l.expected_points(mover) for l in analysis.lines if l.move != line.move]
        if others and max(others) >= 0.90:
            continue
        if "sacrificio" in motifs.tactical_kind(board, line.move):
            return line
    return None
