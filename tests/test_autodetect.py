"""Detección automática del tablero en varias pantallas (sin marcar la región)."""
from unittest import mock

import chess
import numpy as np
import pytest

from chess_overlay import calibration as c
from tests.synth import font_available, render_board, render_screen

pytestmark = pytest.mark.skipif(not font_available(), reason="Falta la fuente Segoe UI Symbol")

MONS = [{"left": 0, "top": 0, "width": 1920, "height": 1080},
        {"left": 1920, "top": 0, "width": 1920, "height": 1080}]


class FakeCap:
    def __init__(self, screens):
        self.screens = screens

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def grab_region(self, x, y, w, h):
        return self.screens[x][0:h, 0:w].copy()


def test_finds_board_on_second_monitor(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "CALIB_DIR", tmp_path)
    board = render_screen(render_board(chess.Board(), 70, "chesscom", True), offset=(500, 200), size=(1920, 1080))
    blank = np.full((1080, 1920, 3), 40, np.uint8)
    with mock.patch.object(c, "ScreenCapture", lambda: FakeCap({0: blank, 1920: board})), \
            mock.patch.object(c.Calibration, "load", side_effect=FileNotFoundError):
        calib, _dbg, idx = c.auto_detect(MONS)
    g = calib.geometry
    assert idx == 1 and g.flipped and abs(g.x - 2420) <= 3 and abs(g.y - 200) <= 3 and abs(g.size - 560) <= 4


def test_nothing_found(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "CALIB_DIR", tmp_path)
    blank = np.full((1080, 1920, 3), 40, np.uint8)
    with mock.patch.object(c, "ScreenCapture", lambda: FakeCap({0: blank, 1920: blank})), \
            mock.patch.object(c.Calibration, "load", side_effect=FileNotFoundError):
        assert c.auto_detect(MONS) is None

class _ScreenCap:
    def __init__(self, img):
        self.img = img

    def grab_region(self, x, y, w, h):
        return self.img[0:h, 0:w].copy()

    def close(self):
        pass


def test_relocate_mid_game_keeps_the_game(tmp_path, monkeypatch):
    """La ventana se mueve y cambia de tamaño en plena partida: se reubica y sigue igual."""
    from chess_overlay import history
    from chess_overlay.engines import make_engine
    from chess_overlay.pipeline import Pipeline
    monkeypatch.setattr(history, "GAMES_DIR", tmp_path)
    start = render_screen(render_board(chess.Board(), 60), offset=(200, 120), size=(1920, 1080))
    calib, _ = c.calibrate_from_image(start)
    pipe = Pipeline(calib.classifier, calib.geometry, make_engine("minimax"), 50, stable_frames=1)
    pipe.games_dir = tmp_path
    board = chess.Board()
    g = pipe.geometry
    pipe.observe(start[g.y:g.y + g.size, g.x:g.x + g.size])
    for san in "e4 e5 Nf3 Nc6".split():
        mv = board.parse_san(san)
        board.push(mv)
        scr = render_screen(render_board(board, 60, highlight=(mv.from_square, mv.to_square)), offset=(200, 120),
                            size=(1920, 1080))
        assert pipe.observe(scr[g.y:g.y + g.size, g.x:g.x + g.size]).board.board_fen() == board.board_fen()
    gid = pipe.game_id
    # Ahora el tablero aparece en otro lugar y más grande, con una jugada más.
    mv = board.parse_san("Bb5")
    board.push(mv)
    moved = render_screen(render_board(board, 72, highlight=(mv.from_square, mv.to_square)), offset=(700, 300),
                          size=(1920, 1080))
    new = c.relocate_live([MONS[0]], calib.classifier, False, cap=_ScreenCap(moved))
    assert new is not None and abs(new.x - 700) <= 3 and abs(new.size - 576) <= 4
    pipe.set_geometry(new)
    pipe.join_now(None)
    obs = pipe.observe(moved[new.y:new.y + new.size, new.x:new.x + new.size])
    assert obs.board.board_fen() == board.board_fen()
    assert len(obs.board.move_stack) == 5 and pipe.game_id == gid  # misma partida, sigue en el historial

import chess
from chess_overlay.pipeline import repair_placement


def test_repair_king_in_check_misread():
    b = chess.Board()
    for u in ("e2e4", "f7f5", "d1h5"):
        b.push_uci(u)
    seen = b.board_fen().replace("rnbqkbnr", "rnbq1bnr")
    assert repair_placement(seen, b) == b.board_fen()


def test_repair_does_not_force_unrelated():
    b = chess.Board()
    assert repair_placement("8/8/8/8/8/8/8/8", b) is None
