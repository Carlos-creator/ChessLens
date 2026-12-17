"""Contrato común de motores.

Todo lo que sugiere jugadas (Stockfish, Lc0, el minimax de respaldo o el agente RL
propio) implementa `Engine`. El resto del sistema solo conoce esta interfaz, así que
cambiar de motor es cambiar una línea de configuración.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import chess
import chess.engine


@dataclass
class Line:
    move: chess.Move
    score: chess.engine.PovScore  # siempre relativo a un color concreto
    pv: list[chess.Move] = field(default_factory=list)

    def expected_points(self, color: chess.Color) -> float:
        """Puntos esperados (0..1) para `color`, modelo de Lichess."""
        return expected_points(self.score, color)

    def cp(self, color: chess.Color) -> int:
        return self.score.pov(color).score(mate_score=100_000)


@dataclass
class Analysis:
    lines: list[Line]
    depth: int | None = None
    engine: str = ""

    @property
    def best(self) -> Line:
        return self.lines[0]


def expected_points(score: chess.engine.PovScore, color: chess.Color) -> float:
    return score.pov(color).wdl(model="lichess").expectation()


class Engine(ABC):
    name: str = "engine"

    @abstractmethod
    def analyse(self, board: chess.Board, movetime_ms: int = 300, multipv: int = 1) -> Analysis:
        """Analiza `board`. Devuelve hasta `multipv` líneas ordenadas de mejor a peor."""

    def evaluate_move(self, board: chess.Board, move: chess.Move, movetime_ms: int = 300) -> Line:
        """Evalúa una jugada concreta (la que se jugó de verdad)."""
        after = board.copy(stack=False)
        after.push(move)
        if after.is_game_over():
            outcome = after.outcome()
            if outcome.winner is None:
                score = chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE)
            else:
                # MateGiven (Mate(0)) desde el punto de vista del ganador.
                score = chess.engine.PovScore(chess.engine.MateGiven, outcome.winner)
            return Line(move, score, [move])
        reply = self.analyse(after, movetime_ms, 1)
        return Line(move, reply.best.score, [move] + reply.best.pv)

    def stop(self) -> None:
        """Corta la búsqueda en curso (desde otro hilo): devuelve lo encontrado hasta ahí."""

    def close(self) -> None:  # pragma: no cover - por defecto nada
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
