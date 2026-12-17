"""Calibrar a mitad de partida no debe aprender mal las piezas (p. ej. un caballo como torre)."""
import chess
import pytest

from chess_overlay import calibration as c
from tests.synth import font_available, render_board, render_screen

pytestmark = pytest.mark.skipif(not font_available(), reason="Falta la fuente Segoe UI Symbol")

MID = "4r3/1ppk2pp/2n2p2/p7/8/2N2N2/P2B1PPP/R5K1"  # caballos en c6, c3 y f3


def _screen(board, flipped):
    return render_screen(render_board(board, 70, "chesscom", flipped), offset=(100, 80), size=(900, 800))


def test_mid_game_without_known_pieces_asks_for_start(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "CALIB_DIR", tmp_path)
    scr = _screen(chess.Board(MID + " w - - 0 1"), True)
    with pytest.raises(c.NotStartPosition):
        c.calibrate_from_image(scr, (0, 0), (100, 80, 560))


def test_mid_game_reuses_pieces_learned_at_start(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "CALIB_DIR", tmp_path)
    start, _ = c.calibrate_from_image(_screen(chess.Board(), False), (0, 0), (100, 80, 560))
    start.save()
    assert (tmp_path / "piezas").exists()
    scr = _screen(chess.Board(MID + " w - - 0 1"), True)
    calib, _ = c.calibrate_from_image(scr, (0, 0), (100, 80, 560))
    assert calib.reused and calib.geometry.flipped
    crop = scr[80:80 + 560, 100:100 + 560]
    assert calib.classifier.classify(crop, True).placement_fen() == MID
