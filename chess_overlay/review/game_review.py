"""Revisión de partida completa (post-partida) y revisor incremental (en vivo)."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

import chess
import chess.pgn

from ..engines.base import Analysis, Engine
from .book import OpeningBook
from .classes import DISPLAY_ORDER, MoveClass
from .classify import MoveReview, classify_move, terminal_analysis
from .coach import comment_for, fmt_score


class LiveReviewer:
    """Clasifica cada jugada nueva reutilizando el análisis de la posición anterior."""

    def __init__(self, book: OpeningBook | None = None):
        self.book = book or OpeningBook()
        self.reviews: list[MoveReview] = []
        self._prev_analysis: Analysis | None = None
        self._prev_board: chess.Board | None = None

    def reset(self) -> None:
        self.reviews.clear()
        self._prev_analysis = None
        self._prev_board = None

    def _follows(self, move: chess.Move, board: chess.Board) -> bool:
        """La jugada parte de la posición analizada antes (si un análisis se saltó, no se clasifica)."""
        b = self._prev_board.copy(stack=False)
        b.push(move)
        return b.board_fen() == board.board_fen()

    def on_position(self, board: chess.Board, analysis: Analysis, last_move: chess.Move | None) -> MoveReview | None:
        """Llamar con cada posición nueva. Si se conoce la jugada que llevó aquí, la clasifica."""
        review = None
        if (last_move is not None and self._prev_board is not None and self._prev_analysis is not None
                and last_move in self._prev_board.legal_moves and self._follows(last_move, board)):
            prev = self.reviews[-1] if self.reviews else None
            review = classify_move(self._prev_board, last_move, self._prev_analysis, analysis, prev, self.book)
            review.comment = comment_for(review, self._prev_board)
            self.reviews.append(review)
        self._prev_board = board.copy()
        self._prev_analysis = analysis
        return review


@dataclass
class GameReview:
    start: chess.Board
    reviews: list[MoveReview]
    headers: dict = field(default_factory=dict)

    def counts(self, color: chess.Color) -> Counter:
        return Counter(r.cls for r in self.reviews if r.color == color)

    def accuracy(self, color: chess.Color) -> float:
        accs = [r.accuracy for r in self.reviews if r.color == color]
        if not accs:
            return 0.0
        # Media armónica-aritmética (penaliza los errores grandes como hace Lichess).
        arith = sum(accs) / len(accs)
        harm = len(accs) / sum(1 / max(a, 1.0) for a in accs)
        return (arith + harm) / 2

    def key_moments(self, n: int = 3) -> list[MoveReview]:
        bad = [r for r in self.reviews if r.cls in (MoveClass.BLUNDER, MoveClass.MISTAKE, MoveClass.MISS)]
        good = [r for r in self.reviews if r.cls in (MoveClass.BRILLIANT, MoveClass.GREAT, MoveClass.TRICKY)]
        bad.sort(key=lambda r: -r.ep_loss)
        return (bad[:n] + good[:2])

    def teacher_summary(self) -> list[str]:
        """Consejos generales de 'profesor' por bando y por fase."""
        tips: list[str] = []
        for color, name in ((chess.WHITE, "Blancas"), (chess.BLACK, "Negras")):
            mine = [r for r in self.reviews if r.color == color]
            if not mine:
                continue
            c = self.counts(color)
            acc = self.accuracy(color)
            phases = {"apertura": [], "medio juego": [], "final": []}
            for r in mine:
                ph = "apertura" if r.ply <= 20 else ("final" if r.ply > 60 else "medio juego")
                phases[ph].append(r.ep_loss)
            worst_phase = max(phases, key=lambda k: (sum(phases[k]) / len(phases[k])) if phases[k] else 0)
            line = f"{name}: precisión {acc:.1f}%."
            if c[MoveClass.BLUNDER] or c[MoveClass.MISTAKE]:
                line += (f" {c[MoveClass.BLUNDER]} error(es) grave(s) y {c[MoveClass.MISTAKE]} error(es); "
                         f"la fase más débil fue {'la' if worst_phase == 'apertura' else 'el'} {worst_phase}.")
            if c[MoveClass.MISS]:
                line += f" Dejaste pasar {c[MoveClass.MISS]} oportunidad(es) tras errores del rival: revisa las tácticas."
            if c[MoveClass.BRILLIANT] or c[MoveClass.GREAT]:
                line += f" Destacan {c[MoveClass.BRILLIANT]} brillante(s) y {c[MoveClass.GREAT]} genial(es)."
            if c[MoveClass.TRICKY]:
                line += f" Planteaste {c[MoveClass.TRICKY]} jugada(s) engañosa(s) que exigían precisión al rival."
            hanging = sum(1 for r in mine if "Deja colgando" in r.comment)
            if hanging:
                line += f" Consejo: antes de mover, revisa qué piezas quedan sin defensa ({hanging} vez/veces dejaste una colgando)."
            tips.append(line)
        return tips

    def to_pgn(self) -> str:
        game = chess.pgn.Game()
        game.setup(self.start)
        for k, v in self.headers.items():
            game.headers[k] = v
        node = game
        for r in self.reviews:
            node = node.add_variation(r.move)
            if r.cls.nag:
                node.nags.add(r.cls.nag)
            node.comment = f"[{r.cls.label}] {r.comment} (eval {fmt_score(r.score_after_white)})"
        return str(game)


def review_game(engine: Engine, moves: list[chess.Move], start: chess.Board | None = None,
                movetime_ms: int = 500, book: OpeningBook | None = None, progress=None) -> GameReview:
    """Analiza una partida completa: n+1 análisis multipv=2 (uno por posición)."""
    start = (start or chess.Board()).copy()
    board = start.copy()
    analyses: list[Analysis] = []
    boards: list[chess.Board] = []
    for i in range(len(moves) + 1):
        boards.append(board.copy())
        analyses.append(engine.analyse(board, movetime_ms, 2) if not board.is_game_over(claim_draw=True)
                        else terminal_analysis(board))
        if progress:
            progress(i, len(moves))
        if i < len(moves):
            board.push(moves[i])
    book = book or OpeningBook()
    reviews: list[MoveReview] = []
    for i, mv in enumerate(moves):
        prev = reviews[-1] if reviews else None
        r = classify_move(boards[i], mv, analyses[i], analyses[i + 1], prev, book)
        r.comment = comment_for(r, boards[i])
        reviews.append(r)
    return GameReview(start, reviews)


__all__ = ["GameReview", "LiveReviewer", "review_game", "DISPLAY_ORDER"]
