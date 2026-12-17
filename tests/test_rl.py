"""Pruebas del agente RL: codificación, MCTS y el motor ONNX con una red mínima sin entrenar."""
import chess
import numpy as np
import pytest

from chess_overlay.rl import mcts
from chess_overlay.rl.encoding import encode, legal_indices, move_index


def test_encoding_is_color_symmetric():
    b = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
    m = b.mirror()  # misma posición con colores invertidos y le toca a negras
    assert np.array_equal(encode(b)[:12], encode(m)[:12])


def test_legal_indices_unique_and_in_range():
    for fen in (chess.STARTING_FEN, "8/P7/8/8/8/8/k6K/8 w - - 0 1", "r3k2r/8/8/8/8/8/8/R3K2R b KQkq - 0 1"):
        b = chess.Board(fen)
        moves, idx = legal_indices(b)
        main = idx[idx >= 0]
        assert len(main) == len(set(main.tolist())) and main.max() < 4096
        # solo las subpromociones quedan fuera de la política (-1)
        assert all((i < 0) == (mv.promotion not in (None, chess.QUEEN)) for mv, i in zip(moves, idx))
        assert all(move_index(mv, b.turn) == i for mv, i in zip(moves, idx) if i >= 0)


def _material_evaluator(boards):
    """Evaluador falso: prior uniforme y valor = material del bando que mueve."""
    vals = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
    out_p, out_v = [], []
    for b in boards:
        moves = list(b.legal_moves)
        out_p.append((moves, np.full(len(moves), 1 / max(1, len(moves)))))
        s = sum(v * (len(b.pieces(t, b.turn)) - len(b.pieces(t, not b.turn))) for t, v in vals.items())
        out_v.append(np.tanh(s / 5))
    return out_p, np.array(out_v)


def test_mcts_finds_mate_in_one_and_free_queen():
    mate = chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1")
    t = mcts.Tree(mate)
    mcts.run([t], 300, _material_evaluator)
    assert mcts.best_lines(t, 1)[0][0] == chess.Move.from_uci("a1a8")

    hang = chess.Board("4k3/8/8/3q4/8/8/8/3RK3 w - - 0 1")
    t = mcts.Tree(hang)
    mcts.run([t], 300, _material_evaluator)
    assert mcts.best_lines(t, 1)[0][0] == chess.Move.from_uci("d1d5")


def test_rl_engine_end_to_end(tmp_path):
    torch = pytest.importorskip("torch")
    pytest.importorskip("onnxruntime")
    from chess_overlay.engines import make_engine
    from chess_overlay.rl.model import PolicyValueNet, export_onnx

    torch.manual_seed(0)
    path = tmp_path / "tiny.onnx"
    export_onnx(PolicyValueNet(blocks=1, ch=16), path)
    with make_engine(f"rl:{path}") as eng:
        b = chess.Board()
        a = eng.analyse(b, 150, 2)
        assert len(a.lines) == 2
        assert all(l.move in b.legal_moves for l in a.lines)
        assert a.lines[0].score is not None
