"""Chess960: posición inicial de Fischer, enroques, turno, historial y motor."""
import chess
import pytest

from chess_overlay import history
from chess_overlay.engines import make_engine
from chess_overlay.engines.uci import find_stockfish
from chess_overlay.tracker import GameTracker, guess_board, start_position

POS = 3  # BQNNRKRB: rey en f1 entre torres en e1 y g1; tras Ne3 Ne6 el enroque corto deja rey g1, torre f1


def test_start_position_recognizes_classic_and_960():
    assert not start_position(chess.STARTING_BOARD_FEN).chess960
    b = start_position(chess.Board.from_chess960_pos(POS).board_fen())
    assert b.chess960 and b.board_fen() == chess.Board.from_chess960_pos(POS).board_fen()
    assert start_position("8/8/8/8/8/8/8/K6k") is None


def test_tracker_follows_960_game_with_castling():
    t = GameTracker()
    ref = chess.Board.from_chess960_pos(POS)
    u = t.update(ref.board_fen())
    assert u.new_game and u.changed and t.board.chess960 and t.synced
    for san in ("Ne3", "Ne6", "O-O"):
        mv = ref.push_san(san)
        u = t.update(ref.board_fen())
        assert u.changed and u.move == mv, san
    before = t.board.copy()
    before.pop()
    assert before.is_castling(u.move)
    assert t.board.piece_at(chess.G1) == chess.Piece(chess.KING, chess.WHITE)
    assert t.board.piece_at(chess.F1) == chess.Piece(chess.ROOK, chess.WHITE)
    assert t.board.turn == chess.BLACK and not t.board.has_castling_rights(chess.WHITE)
    # Las negras siguen pudiendo enrocar.
    assert t.board.has_kingside_castling_rights(chess.BLACK)


def test_classic_start_after_960_game_is_classic():
    t = GameTracker()
    t.update(chess.Board.from_chess960_pos(POS).board_fen())
    u = t.update(chess.STARTING_BOARD_FEN)
    assert u.new_game and not t.board.chess960


def test_guess_board_960_keeps_castling_with_unmoved_rooks():
    b = guess_board(chess.Board.from_chess960_pos(POS).board_fen(), chess.WHITE, chess960=True)
    assert b.chess960 and b.is_valid()
    assert b.has_kingside_castling_rights(chess.WHITE) and b.has_queenside_castling_rights(chess.BLACK)
    # La versión clásica no da enroques con el rey fuera de e1.
    assert not guess_board(chess.Board.from_chess960_pos(POS).board_fen(), chess.WHITE).has_castling_rights(chess.WHITE)


def test_history_keeps_960(tmp_path):
    start = chess.Board.from_chess960_pos(POS)
    b = start.copy()
    moves = [b.push_san(s) for s in ("Ne3", "Ne6", "O-O")]
    gid = history.new_game_id(base=tmp_path)
    history.save_game(gid, start, moves, tmp_path)
    loaded, loaded_moves = history.list_games(tmp_path)[0].load()
    assert loaded.chess960 and loaded.board_fen() == start.board_fen() and loaded_moves == moves


@pytest.mark.skipif(find_stockfish() is None, reason="Falta Stockfish")
def test_stockfish_analyses_960():
    b = chess.Board.from_chess960_pos(POS)
    for san in ("Ne3", "Ne6"):
        b.push_san(san)
    e = make_engine("stockfish")
    try:
        an = e.analyse(b, 200, 3)
    finally:
        e.close()
    assert all(line.move in b.legal_moves for line in an.lines)


def test_report_for_960_game(tmp_path):
    from chess_overlay.pipeline import report_for_saved
    start = chess.Board.from_chess960_pos(POS)
    b = start.copy()
    moves = [b.push_san(s) for s in ("Ne3", "Ne6", "O-O", "O-O")]
    history.save_game(history.new_game_id(base=tmp_path), start, moves, tmp_path)
    g = history.list_games(tmp_path)[0]
    with make_engine("minimax") as eng:
        path = report_for_saved(eng, g, movetime_ms=60)
    html = path.read_text(encoding="utf-8")
    assert "O-O" in html and g.has_report
