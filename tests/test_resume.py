"""Reanudar una partida guardada al volver a iniciar el overlay a mitad de partida."""
import chess

from chess_overlay import history
from chess_overlay.pipeline import Pipeline
from chess_overlay.tracker import TrackUpdate


def _pipeline(tmp_path):
    p = Pipeline.__new__(Pipeline)  # sin visión ni motor: solo la lógica de partidas
    from chess_overlay.tracker import GameTracker
    p.tracker, p.games_dir, p.game_id = GameTracker(), tmp_path, None
    return p


def test_resume_saved_game_after_one_more_move(tmp_path):
    start = chess.Board()
    moves = [chess.Move.from_uci(m) for m in ("e2e4", "e7e5", "g1f3", "b8c6")]
    gid = history.new_game_id(base=tmp_path)
    history.save_game(gid, start, moves, tmp_path)

    after = start.copy()
    for mv in moves + [chess.Move.from_uci("f1b5")]:
        after.push(mv)
    p = _pipeline(tmp_path)
    upd = p._try_resume(after.board_fen(), TrackUpdate(chess.Board(), None, True, True))
    assert p.game_id == gid
    assert upd.move == chess.Move.from_uci("f1b5")
    assert len(p.tracker.board.move_stack) == 5 and p.tracker.board.turn == chess.BLACK


def test_unrelated_position_starts_new_game(tmp_path):
    gid = history.new_game_id(base=tmp_path)
    history.save_game(gid, chess.Board(), [chess.Move.from_uci("d2d4")], tmp_path)
    p = _pipeline(tmp_path)
    other = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
    original = TrackUpdate(other, None, True, True, "nueva")
    assert p._try_resume(other.board_fen(), original) is original
    assert p.game_id is None

def test_join_in_progress_game_with_chosen_turn(tmp_path):
    p = _pipeline(tmp_path)
    p.last_game_id = None
    p._current_game = lambda: None
    pos = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
    p.join_now(chess.BLACK)
    upd = p._join_here(pos.board_fen(), chess.BLACK)
    assert upd.new_game and upd.board.turn == chess.BLACK and p.tracker.synced
    p.join_now(None)  # detectar solo: el resaltado dice que movieron negras -> turno de blancas
    upd = p._join_here(pos.board_fen(), chess.BLACK)
    assert upd.board.turn == chess.WHITE

def test_flipped_board_is_detected_and_fixed(tmp_path, monkeypatch):
    """Calibrado jugando con negras y luego una partida con blancas: la lectura sale espejada
    (peones en la 1.ª fila) y las flechas proponían mover peones hacia atrás."""
    import numpy as np
    from chess_overlay.engines.base import Analysis, Line
    from chess_overlay.geometry import BoardGeometry
    from chess_overlay.pipeline import Pipeline
    from chess_overlay.vision.classifier import ClassifiedBoard

    class FakeClassifier:
        def classify(self, img, flipped):
            b = chess.Board()
            if not flipped:  # el tablero real tiene las blancas abajo
                return _labels(b)
            return _labels(b.transform(chess.flip_vertical).transform(chess.flip_horizontal))

    def _labels(b):
        return ClassifiedBoard([(b.piece_at(sq).symbol() if b.piece_at(sq) else ".") for sq in chess.SQUARES], [1.0] * 64)

    class FakeEngine:
        name = "fake"
        def analyse(self, board, ms, multipv=1):
            mv = next(iter(board.legal_moves))
            return Analysis([Line(mv, chess.engine.PovScore(chess.engine.Cp(0), board.turn), [mv])], 1)

    monkeypatch.setattr("chess_overlay.history.GAMES_DIR", tmp_path, raising=False)
    p = Pipeline(FakeClassifier(), BoardGeometry(0, 0, 400, flipped=True), FakeEngine(), 100, stable_frames=1)
    p.games_dir = tmp_path
    res = p.step(np.zeros((400, 400, 3), np.uint8))
    assert res is not None and res.flipped is False
    assert res.board.board_fen() == chess.STARTING_BOARD_FEN
