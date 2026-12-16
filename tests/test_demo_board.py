"""La visión sobre el tablero demo real (renderizado por Qt fuera de pantalla)."""
import os
import sys
from pathlib import Path

import chess
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# El backend offscreen no ve las fuentes del sistema si no se lo indicamos.
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from chess_overlay.calibration import calibrate_from_image  # noqa: E402
from tests.synth import random_position  # noqa: E402


def _grab(widget) -> np.ndarray:
    img = widget.grab().toImage().convertToFormat(widget.grab().toImage().Format.Format_RGB888)
    arr = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine())
    arr = arr[:, : img.width() * 3].reshape(img.height(), img.width(), 3)
    return np.ascontiguousarray(arr[:, :, ::-1])


@pytest.mark.parametrize("flipped", [False, True])
def test_demo_board_vision(flipped):
    from demo_board import DemoBoard
    app = QApplication.instance() or QApplication([])
    w = DemoBoard(sq=64)
    w.flipped = flipped
    calib, _ = calibrate_from_image(_grab(w))
    g = calib.geometry
    assert g.flipped == flipped
    for seed in range(10):
        board, _ = random_position(8 + 4 * seed, seed)
        w.board = board
        shot = _grab(w)
        res = calib.classifier.classify(shot[g.y:g.y + g.size, g.x:g.x + g.size], g.flipped)
        assert res.placement_fen() == board.board_fen(), seed
    app.processEvents()
