"""Prueba de punta a punta sin pantalla: imágenes sintéticas -> FEN -> motor -> clasificación -> reporte."""
import chess
import pytest

from chess_overlay.calibration import calibrate_from_image
from chess_overlay.engines import make_engine
from chess_overlay.pipeline import Pipeline
from chess_overlay.review import MoveClass
from tests.synth import font_available, render_board, render_screen

pytestmark = pytest.mark.skipif(not font_available(), reason="Falta la fuente Segoe UI Symbol")


def test_end_to_end_synthetic_game(tmp_path, monkeypatch):
    sq = 60
    screen = render_screen(render_board(chess.Board(), sq), offset=(200, 120))
    calib, _ = calibrate_from_image(screen)
    g = calib.geometry
    engine = make_engine("minimax")
    pipe = Pipeline(calib.classifier, g, engine, movetime_ms=150)
    pipe.games_dir = tmp_path / "partidas"

    def frame(board, last=None):
        hl = (last.from_square, last.to_square) if last else None
        scr = render_screen(render_board(board, sq, highlight=hl), offset=(200, 120))
        return scr[g.y:g.y + g.size, g.x:g.x + g.size]

    board = chess.Board()
    results = []
    for _ in range(2):  # antirrebote: hacen falta 2 frames iguales
        r = pipe.step(frame(board))
    assert r is not None and r.new_game and r.analysis is not None
    for san in "e4 e5 Bc4 Nc6 Qh5 Nf6 Qxf7#".split():
        mv = board.parse_san(san)
        board.push(mv)
        img = frame(board, mv)
        assert pipe.step(img) is None          # primer frame: espera confirmación
        r = pipe.step(img)
        assert r is not None and r.board.board_fen() == board.board_fen()
        results.append(r)

    reviews = [r.review for r in results]
    assert all(rv is not None for rv in reviews)
    assert [rv.san for rv in reviews] == "e4 e5 Bc4 Nc6 Qh5 Nf6 Qxf7#".split()
    assert reviews[5].cls == MoveClass.BLUNDER
    assert results[-1].board.is_checkmate()

    # La partida quedó guardada sola, con id de fecha y hora, y su análisis va a su carpeta.
    from chess_overlay import history
    games = history.list_games(pipe.games_dir)
    assert len(games) == 1 and games[0].moves == 7 and games[0].result == "1-0"
    html_path = pipe.post_game_report(movetime_ms=100)
    assert html_path == games[0].report_path and html_path.exists()
    assert "$4" in (games[0].folder / "analisis.pgn").read_text(encoding="utf-8")
    engine.close()


