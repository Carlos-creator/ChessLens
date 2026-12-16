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
