"""Importar partidas como en otras GUIs de ajedrez: pegar un PGN (una o varias partidas),
un FEN, o un enlace / código de partida de Lichess.

Lichess tiene una API pública de exportación (https://lichess.org/game/export/<id>), así que
basta el enlace o el código de 8 letras. Chess.com no permite descargar una partida suelta por
su id: ahí se usa Compartir -> PGN y se pega el texto.
"""
from __future__ import annotations

import io
import re
import urllib.request

import chess
import chess.pgn

from . import history

_LICHESS = re.compile(r"(?:lichess\.org/(?:[a-z]+/)?)?\b([A-Za-z0-9]{8})(?:[A-Za-z0-9]{4})?\b")


class ImportErrorMsg(ValueError):
    """Error con un mensaje para mostrar tal cual al usuario."""


def _fetch_lichess(game_id: str) -> str:
    url = f"https://lichess.org/game/export/{game_id}?clocks=false&evals=false&literate=false"
    req = urllib.request.Request(url, headers={"Accept": "application/x-chess-pgn", "User-Agent": "ChessLens"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.read().decode("utf-8")
    except Exception as exc:
        raise ImportErrorMsg(f"No pude bajar la partida {game_id} de Lichess ({exc}).") from exc


def parse_games(text: str, fetch=_fetch_lichess) -> list[chess.pgn.Game]:
    """Convierte lo que pegó el usuario en partidas."""
    text = text.strip()
    if not text:
        raise ImportErrorMsg("Pega un PGN, un FEN o un enlace de Lichess.")
    if "chess.com" in text and "[" not in text and "1." not in text:
        raise ImportErrorMsg("Chess.com no deja bajar una partida por su enlace. En la partida usa "
                             "Compartir → PGN, copia el texto y pégalo aquí.")
    # FEN suelto: una "partida" que empieza en esa posición (para analizar desde ahí).
    if text.split()[0].count("/") == 7 and "[" not in text and "://" not in text and len(text.split()) <= 6:
        try:
            board = chess.Board(text)
        except ValueError as exc:
            raise ImportErrorMsg(f"El FEN no es válido: {exc}") from exc
        g = chess.pgn.Game()
        g.setup(board)
        return [g]
    # Enlace o código de Lichess.
    if "[" not in text and not re.search(r"\d+\.", text):
        m = _LICHESS.search(text)
        if m and ("lichess" in text or len(text) in (8, 12)):
            text = fetch(m.group(1))
        else:
            raise ImportErrorMsg("No reconocí el formato. Pega un PGN, un FEN o un enlace de Lichess.")
    games = []
    stream = io.StringIO(text)
    while (g := chess.pgn.read_game(stream)) is not None:
        if g.errors:
            raise ImportErrorMsg(f"El PGN tiene una jugada ilegal o mal escrita: {g.errors[0]}")
        games.append(g)
    if not games:
        raise ImportErrorMsg("No encontré ninguna partida en el texto.")
    return games


def save_imported(game: chess.pgn.Game, base=None) -> history.SavedGame:
    """Guarda la partida en el historial con un id nuevo de fecha y hora (nunca se repite)."""
    gid = history.new_game_id(base=base)
    history.save_game(gid, game.board(), list(game.mainline_moves()), base,
                      headers={k: v for k, v in game.headers.items() if k not in ("Round",)})
    return next(g for g in history.list_games(base) if g.game_id == gid)
