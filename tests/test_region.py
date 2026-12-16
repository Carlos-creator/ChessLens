"""Calibrar solo dentro de la región que elige el usuario."""
import chess
import pytest

import chess_overlay.calibration as C
from tests.synth import font_available, render_board, render_screen

pytestmark = pytest.mark.skipif(not font_available(), reason="Falta la fuente Segoe UI Symbol")


@pytest.mark.parametrize("area", [(250, 100, 600, 600), (300, 150, 480, 480), (280, 140, 700, 520)])
def test_calibrate_area_finds_board_inside_selection(area, tmp_path, monkeypatch):
    screen = render_screen(render_board(chess.Board(), 60, "chesscom", True), offset=(300, 150))

    class FakeCap:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def grab_region(self, x, y, w, h):
            return screen[y:y + h, x:x + w].copy()

    monkeypatch.setattr(C, "ScreenCapture", FakeCap)
    monkeypatch.setattr(C, "CALIB_DIR", tmp_path)
    calib, _ = C.calibrate_area(*area)
    g = calib.geometry
    assert abs(g.x - 300) <= 2 and abs(g.y - 150) <= 2 and abs(g.size - 480) <= 4 and g.flipped
    assert (tmp_path / "calib.json").exists()


def test_recalibrate_mid_game_only_relocates(tmp_path, monkeypatch):
    """Si la ventana se movió a mitad de partida, Calibrar reubica sin reaprender las piezas."""
    screens = {}

    class FakeCap:
        def __init__(self, *a):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def grab_region(self, x, y, w, h):
            return screens["now"][y:y + h, x:x + w].copy()

    monkeypatch.setattr(C, "ScreenCapture", FakeCap)
    monkeypatch.setattr(C, "CALIB_DIR", tmp_path)
    screens["now"] = render_screen(render_board(chess.Board(), 60, "lichess"), offset=(300, 150))
    first, _ = C.calibrate_area(250, 100, 600, 600)
    assert not first.reused
    mid = chess.Board("r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/3P1N2/PPP2PPP/RNBQK2R w KQkq - 1 5")
    screens["now"] = render_screen(render_board(mid, 60, "lichess"), offset=(420, 200))
    second, _ = C.calibrate_area(380, 160, 600, 600)
    assert second.reused and abs(second.geometry.x - 420) <= 2 and abs(second.geometry.y - 200) <= 2
    img = screens["now"][second.geometry.y:second.geometry.y + second.geometry.size,
                         second.geometry.x:second.geometry.x + second.geometry.size]
    assert second.classifier.classify(img, False).placement_fen() == mid.board_fen()
