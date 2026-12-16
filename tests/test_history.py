from datetime import datetime

import chess

from chess_overlay import history
from chess_overlay.engines import make_engine
from chess_overlay.pipeline import report_for_saved


def test_ids_never_repeat(tmp_path):
    now = datetime(2026, 12, 16, 20, 19, 6)
    ids = [history.new_game_id(now, tmp_path) for _ in range(3)]
    assert ids == ["2026-12-16_20-19-06", "2026-12-16_20-19-06_2", "2026-12-16_20-19-06_3"]


def test_save_list_and_analyse_past_game(tmp_path):
    b = chess.Board()
    moves = []
    for san in "f3 e5 g4 Qh4#".split():
        moves.append(b.push_san(san))
    gid = history.new_game_id(base=tmp_path)
    history.save_game(gid, chess.Board(), moves[:2], tmp_path)   # se guarda jugada a jugada…
    history.save_game(gid, chess.Board(), moves, tmp_path)       # …y se reescribe la misma
    other = history.new_game_id(base=tmp_path)
    history.save_game(other, chess.Board(), moves[:1], tmp_path)

    games = history.list_games(tmp_path)
    assert [g.game_id for g in games] == sorted([gid, other], reverse=True)
    g = next(x for x in games if x.game_id == gid)
    assert g.moves == 4 and g.result == "0-1" and not g.has_report
    with make_engine("minimax") as eng:
        path = report_for_saved(eng, g, movetime_ms=60)
    assert path == g.report_path and g.has_report and "✓ análisis" in g.label
