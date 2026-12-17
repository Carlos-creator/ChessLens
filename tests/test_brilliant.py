"""✨ Buscar brillantes: elegir, entre las jugadas del motor, un sacrificio que mantiene la ventaja."""
import chess
import chess.engine

from chess_overlay.engines.base import Analysis, Line
from chess_overlay.review import classify, motifs


def _line(b, uci, cp):
    return Line(chess.Move.from_uci(uci), chess.engine.PovScore(chess.engine.Cp(cp), b.turn))


def test_finds_sound_sacrifice(monkeypatch):
    b = chess.Board()
    a = Analysis([_line(b, "e2e4", 60), _line(b, "g1f3", 50), _line(b, "d2d4", 55)])
    monkeypatch.setattr(motifs, "tactical_kind", lambda bd, m: {"sacrificio"} if m.uci() == "g1f3" else set())
    br = classify.find_brilliant(b, a)
    assert br is not None and br.move.uci() == "g1f3"


def test_ignores_sacrifice_that_loses(monkeypatch):
    b = chess.Board()
    a = Analysis([_line(b, "e2e4", 60), _line(b, "g1f3", -150)])
    monkeypatch.setattr(motifs, "tactical_kind", lambda bd, m: {"sacrificio"} if m.uci() == "g1f3" else set())
    assert classify.find_brilliant(b, a) is None


def test_ignores_when_already_winning_anyway(monkeypatch):
    b = chess.Board()
    a = Analysis([_line(b, "e2e4", 900), _line(b, "g1f3", 890)])
    monkeypatch.setattr(motifs, "tactical_kind", lambda bd, m: {"sacrificio"} if m.uci() == "g1f3" else set())
    assert classify.find_brilliant(b, a) is None
