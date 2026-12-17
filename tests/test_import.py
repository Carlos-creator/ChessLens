"""Partidas célebres e importación de partidas (PGN, FEN, Lichess)."""
import chess
import pytest

from chess_overlay import history
from chess_overlay.famous import FAMOUS
from chess_overlay.importer import ImportErrorMsg, parse_games, save_imported


@pytest.mark.parametrize("f", FAMOUS, ids=lambda f: f.title)
def test_famous_games_are_legal_and_end_as_in_history(f):
    g = f.game()
    assert not g.errors
    b = g.end().board()
    if b.is_checkmate():
        assert b.result() == f.result
    # la jugada final coincide con la numeración del PGN original
    last = f.moves.rsplit(" ", 1)[0].split()[-1]
    assert g.end().san() == last.split(".")[-1]


def test_parse_pgn_with_several_games():
    text = "\n\n".join(str(f.game()) for f in FAMOUS[:3])
    games = parse_games(text)
    assert [g.headers["White"] for g in games] == [f.white for f in FAMOUS[:3]]


def test_parse_fen_and_bad_input():
    g = parse_games("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3")[0]
    assert g.board().piece_at(chess.F3) == chess.Piece(chess.KNIGHT, chess.WHITE)
    with pytest.raises(ImportErrorMsg):
        parse_games("1. e4 e5 2. Ke3 Nf6")  # jugada ilegal
    with pytest.raises(ImportErrorMsg, match="Compartir"):
        parse_games("https://www.chess.com/game/live/123456789")


def test_lichess_link_uses_export_api():
    seen = []

    def fake(gid):
        seen.append(gid)
        return '[White "A"]\n[Black "B"]\n[Result "1-0"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0\n'

    g = parse_games("https://lichess.org/AbCd1234/black", fetch=fake)[0]
    assert seen == ["AbCd1234"] and g.end().board().is_checkmate()
    parse_games("AbCd1234", fetch=fake)
    assert seen[-1] == "AbCd1234"


def test_save_imported_keeps_players_and_resignation(tmp_path):
    saved = save_imported(FAMOUS[8].game(), base=tmp_path)  # Kasparov–Topalov, gana por abandono
    assert saved.result == "1-0" and "Kasparov" in saved.players and saved.moves == 87
    again = save_imported(FAMOUS[8].game(), base=tmp_path)
    assert again.game_id != saved.game_id
    assert len(history.list_games(tmp_path)) == 2
