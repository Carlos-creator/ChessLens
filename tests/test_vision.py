import chess
import pytest

from chess_overlay.vision import TemplateClassifier, locate_board
from tests.synth import THEMES, font_available, random_position, render_board, render_screen

pytestmark = pytest.mark.skipif(not font_available(), reason="Falta la fuente Segoe UI Symbol")


@pytest.mark.parametrize("theme", list(THEMES))
@pytest.mark.parametrize("flipped", [False, True])
def test_locate_calibrate_and_classify(theme, flipped):
    sq = 64
    start_img = render_board(chess.Board(), sq, theme, flipped)
    screen = render_screen(start_img, offset=(137, 91))
    loc = locate_board(screen)
    assert loc is not None
    x, y, size = loc
    assert abs(x - 137) <= 3 and abs(y - 91) <= 3 and abs(size - 8 * sq) <= 6

    crop = screen[y:y + size, x:x + size]
    assert TemplateClassifier.detect_flipped(crop) == flipped
    clf = TemplateClassifier.calibrate(crop, flipped)

    errors = 0
    for seed in range(15):
        board, last = random_position(10 + seed * 3, seed)
        hl = (last.from_square, last.to_square) if last else None
        img = render_board(board, sq, theme, flipped, highlight=hl)
        scr = render_screen(img, offset=(137, 91), seed=seed)
        result = clf.classify(scr[y:y + size, x:x + size], flipped)
        if result.placement_fen() != board.board_fen():
            errors += 1
    assert errors == 0
