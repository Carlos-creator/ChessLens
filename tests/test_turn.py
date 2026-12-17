"""Que el turno no se pierda: lecturas falsas (arrastre, puntitos) y deducción por resaltado."""
import chess
import pytest

from chess_overlay.calibration import calibrate_from_image
from chess_overlay.engines import make_engine
from chess_overlay.pipeline import Pipeline
from chess_overlay.tracker import GameTracker
from tests.synth import font_available, render_board, render_screen


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_tracker_ignores_glitch_and_keeps_turn():
    clock = FakeClock()
    t = GameTracker(clock=clock, resync_seconds=2.0)
    t.update(chess.STARTING_BOARD_FEN)
    ref = chess.Board()
    ref.push_san("e4")
    assert t.update(ref.board_fen()).move == ref.peek()
    # Frame basura (pieza a medio arrastrar): se ignora.
    junk = chess.Board(ref.fen())
    junk.remove_piece_at(chess.G8)
    u = t.update(junk.board_fen())
    assert not u.changed and u.board.turn == chess.BLACK
    clock.t += 0.5
    ref.push_san("Nf6")
    u = t.update(ref.board_fen())
    assert u.changed and u.move == ref.peek() and u.board.turn == chess.WHITE and t.synced


def test_tracker_resync_uses_highlight_for_turn():
    clock = FakeClock()
    t = GameTracker(clock=clock, resync_seconds=2.0)
    t.update(chess.STARTING_BOARD_FEN)
    other = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
    assert not t.update(other.board_fen(), chess.BLACK).changed     # aún dudosa
    clock.t += 2.5
    u = t.update(other.board_fen(), chess.BLACK)                     # negras movieron (Nc6)
    assert u.changed and u.new_game and u.board.turn == chess.WHITE


def test_tracker_corrects_guessed_turn_with_highlight():
    t = GameTracker(resync_seconds=0)
    pos = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
    u = t.update(pos.board_fen())             # sin pista: supone blancas
    assert u.board.turn == chess.WHITE
    u = t.update(pos.board_fen(), chess.WHITE)  # el resaltado dice que blancas ya movieron
    assert u.changed and u.board.turn == chess.BLACK


@pytest.mark.skipif(not font_available(), reason="Falta la fuente Segoe UI Symbol")
def test_classifier_dots_and_highlight():
    sq = 60
    screen = render_screen(render_board(chess.Board(), sq), offset=(100, 80))
    calib, _ = calibrate_from_image(screen)
    g = calib.geometry
    b = chess.Board()
    mv = b.push_san("e4")
    b.push_san("e5")
    last = b.peek()
    # Blancas seleccionan el caballo g1: puntitos en f3 y h3.
    img = render_board(b, sq, highlight=(last.from_square, last.to_square), dots=[chess.F3, chess.H3])
    scr = render_screen(img, offset=(100, 80))
    res = calib.classifier.classify(scr[g.y:g.y + g.size, g.x:g.x + g.size], g.flipped)
    assert res.placement_fen() == b.board_fen()
    assert set(res.highlighted) == {last.from_square, last.to_square}
    assert res.last_mover() == chess.BLACK
    assert mv  # noqa


@pytest.mark.skipif(not font_available(), reason="Falta la fuente Segoe UI Symbol")
def test_pipeline_keeps_turn_through_drag_frames():
    sq = 60
    screen = render_screen(render_board(chess.Board(), sq), offset=(100, 80))
    calib, _ = calibrate_from_image(screen)
    g = calib.geometry
    with make_engine("minimax") as eng:
        pipe = Pipeline(calib.classifier, g, eng, movetime_ms=80)

        def feed(img, times=2):
            out = None
            for _ in range(times):
                r = pipe.step(render_screen(img, offset=(100, 80))[g.y:g.y + g.size, g.x:g.x + g.size])
                out = r or out
            return out

        board = chess.Board()
        feed(render_board(board, sq))
        for san in ["e4", "e5", "Nf3", "Nc6", "Bb5"]:
            mv = board.parse_san(san)
            # Varios frames con la pieza arrastrándose a medio camino + puntitos.
            drag = render_board(board, sq, drag=(mv.from_square, (sq // 2, -sq // 2)),
                                dots=[s for s in chess.SQUARES if not board.piece_at(s)][:3])
            assert feed(drag, times=3) is None
            board.push(mv)
            r = feed(render_board(board, sq, highlight=(mv.from_square, mv.to_square)))
            assert r is not None and r.board.turn == board.turn and r.review and r.review.san == san
            best = r.analysis.best.move
            assert board.piece_at(best.from_square).color == board.turn  # flecha del bando correcto


def test_single_misread_square_does_not_break_game():
    """Caso real: tras Qxe7 y ...h6, la dama de e7 se leyó como caballo."""
    import chess
    from chess_overlay.tracker import GameTracker
    t = [0.0]
    tr = GameTracker(clock=lambda: t[0])
    tr.board = chess.Board("3r1rk1/R2bn1pp/3P1p2/1p4B1/2p5/5B2/1PP1QPPK/1N6 w - - 1 20")
    tr.synced = True
    u = tr.update("3r1rk1/R2bQ1pp/3P1p2/1p4B1/2p5/5B2/1PP2PPK/1N6")
    assert u.move == chess.Move.from_uci("e2e7")
    # ...h6 llega con la dama de e7 mal leída como caballo
    u = tr.update("3r1rk1/R2bN1p1/3P1p1p/1p4B1/2p5/5B2/1PP2PPK/1N6")
    assert u.move == chess.Move.from_uci("h7h6") and not u.new_game
    assert tr.board.piece_at(chess.E7) == chess.Piece(chess.QUEEN, chess.WHITE)
    # La mala lectura persiste varios segundos: no es un cambio ni una partida nueva
    for _ in range(5):
        t[0] += 1.0
        u = tr.update("3r1rk1/R2bN1p1/3P1p1p/1p4B1/2p5/5B2/1PP2PPK/1N6")
        assert not u.changed and not u.new_game
    # Basura persistente (p. ej. un popup encima): nunca reemplaza la partida por algo imposible
    for _ in range(5):
        t[0] += 1.0
        u = tr.update("8/4kk2/8/8/8/8/8/8")
        assert not u.new_game
    assert tr.board.piece_at(chess.E7) == chess.Piece(chess.QUEEN, chess.WHITE)

def test_move_dots_and_bad_calibration_squares():
    import numpy as np
    from chess_overlay.vision.classifier import PATCH, TemplateClassifier, _is_marker
    yy, xx = np.mgrid[:PATCH, :PATCH]
    dot = np.full((PATCH, PATCH), 128.0, np.float32)
    dot[(yy - 20) ** 2 + (xx - 20) ** 2 <= 36] = 90.0  # puntito de jugada posible (Lichess)
    assert _is_marker(dot.reshape(-1))
    pawn = np.full((PATCH, PATCH), 128.0, np.float32)
    pawn[10:32, 14:26] = 240.0
    pawn[10:32, 14] = pawn[10:32, 25] = 20.0  # relleno claro y contorno oscuro
    assert not _is_marker(pawn.reshape(-1))
    # Calibración con 1.d4 ya jugado: la plantilla "P" de d2 está vacía y la de d4 tiene un peón.
    empty = np.full(PATCH * PATCH, 128.0, np.float32)
    t = np.stack([pawn.reshape(-1), empty, empty, pawn.reshape(-1)])
    clf = TemplateClassifier(t, ["P", "P", ".", "."], 0.0)
    assert clf.dropped == 2 and clf.template_labels == ["P", "."]
    assert clf.min_piece_fg > 0.1
