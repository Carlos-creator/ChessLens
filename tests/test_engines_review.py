import sys

import chess
import pytest

from chess_overlay.engines import make_engine
from chess_overlay.review import MoveClass, motifs
from chess_overlay.review.game_review import review_game
from chess_overlay.review.report import render_html
from chess_overlay.tracker import GameTracker


@pytest.fixture(scope="module")
def engine():
    e = make_engine("minimax")
    yield e
    e.close()


def test_minimax_finds_mate_in_one(engine):
    b = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
    a = engine.analyse(b, 500, 2)
    assert a.best.move.uci() == "h5f7"
    assert len(a.lines) == 2


def test_own_engine_through_uci_server():
    """El agente propio expuesto por UCI se consume igual que Stockfish."""
    spec = f'uci:"{sys.executable}" -m chess_overlay.engines.uci_server --engine minimax'
    with make_engine(spec) as e:
        a = e.analyse(chess.Board(), 200)
        assert a.best.move in chess.Board().legal_moves


def test_motifs():
    # Horquilla de caballo a rey y torre.
    b = chess.Board("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1")
    assert set(motifs.fork_targets(b, chess.Move.from_uci("b5c7"))) == {chess.A8, chess.E8}
    # Amenaza de mate del pastor.
    b = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/8/PPPP1PPP/RNBQK1NR w KQkq - 2 3")
    assert motifs.threatens_mate(b, chess.Move.from_uci("d1h5"))
    # Sacrificio de alfil en h7 (Bxh7+ con el rey recapturando).
    b = chess.Board("r1bq1rk1/pppn1ppp/4pn2/3p4/1bPP4/2NBPN2/PP3PPP/R1BQK2R w KQ - 0 7")
    assert motifs.is_sacrifice(b, chess.Move.from_uci("d3h7"))
    # Capturar un peón libre no es sacrificio.
    b = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 2")
    assert not motifs.is_sacrifice(b, chess.Move.from_uci("f3e5"))


def test_scholar_mate_review(engine):
    b = chess.Board()
    moves = []
    for san in "e4 e5 Bc4 Nc6 Qh5 Nf6 Qxf7#".split():
        m = b.parse_san(san)
        moves.append(m)
        b.push(m)
    rv = review_game(engine, moves, movetime_ms=200)
    cls = [r.cls for r in rv.reviews]
    assert cls[0] == MoveClass.BOOK
    assert cls[5] == MoveClass.BLUNDER          # 3...Nf6?? permite mate
    assert cls[6] == MoveClass.BEST             # dar mate siempre es la mejor
    assert "mate" in rv.reviews[5].comment
    html = render_html(rv)
    assert "Error grave" in html and "Engañosa" in html  # la leyenda incluye todas las categorías


def test_tracker_follows_moves_and_turn():
    t = GameTracker()
    u = t.update(chess.STARTING_BOARD_FEN)
    assert u.new_game and u.board.turn == chess.WHITE
    ref = chess.Board()
    for san in ["e4", "c5", "Nf3"]:
        ref.push_san(san)
        u = t.update(ref.board_fen())
        assert not u.new_game and u.move == ref.peek()
    assert u.board.turn == chess.BLACK
