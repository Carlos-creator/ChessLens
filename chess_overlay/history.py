"""Historial de partidas: cada partida en su carpeta `partidas/<id>/` con id de fecha y hora.

    partidas/2026-12-16_20-19-06/partida.pgn    (se reescribe en cada jugada: nunca se pierde)
    partidas/2026-12-16_20-19-06/analisis.html  (análisis del profesor, al generarlo)
    partidas/2026-12-16_20-19-06/analisis.pgn   (PGN anotado)

El id es fecha y hora al segundo; si ya existe una carpeta con ese id se agrega un sufijo
(_2, _3…), así que nunca se repite.
"""
from __future__ import annotations
from .paths import DATA_DIR

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import chess
import chess.pgn

GAMES_DIR = DATA_DIR / "partidas"


def new_game_id(now: datetime | None = None, base: Path | None = None) -> str:
    base = base or GAMES_DIR
    stem = (now or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")
    gid, n = stem, 1
    while (base / gid).exists():
        n += 1
        gid = f"{stem}_{n}"
    (base / gid).mkdir(parents=True)  # reservar el id
    return gid


@dataclass
class SavedGame:
    game_id: str
    folder: Path
    moves: int
    result: str
    opening_fen: str
    players: str = ""

    @property
    def pgn_path(self) -> Path:
        return self.folder / "partida.pgn"

    @property
    def report_path(self) -> Path:
        return self.folder / "analisis.html"

    @property
    def has_report(self) -> bool:
        return self.report_path.exists()

    @property
    def label(self) -> str:
        fecha = self.game_id[:10]
        hora = self.game_id[11:19].replace("-", ":")
        extra = self.game_id[19:]
        rep = "  ✓ análisis" if self.has_report else ""
        who = f" · {self.players}" if self.players else ""
        return f"{fecha} {hora}{extra}{who} · {self.moves} jugadas · {self.result}{rep}"

    def load(self) -> tuple[chess.Board, list[chess.Move]]:
        with self.pgn_path.open(encoding="utf-8") as fh:
            game = chess.pgn.read_game(fh)
        return game.board(), list(game.mainline_moves())


def save_game(game_id: str, start: chess.Board, moves: list[chess.Move], base: Path | None = None,
              headers: dict | None = None) -> Path:
    folder = (base or GAMES_DIR) / game_id
    folder.mkdir(parents=True, exist_ok=True)
    game = chess.pgn.Game()
    game.setup(start)
    node = game
    board = start.copy()
    for mv in moves:
        node = node.add_variation(mv)
        board.push(mv)
    game.headers["Event"] = "Overlay chess"
    game.headers["Date"] = game_id[:10].replace("-", ".")
    game.headers["Round"] = game_id
    game.headers["White"] = "Blancas"
    game.headers["Black"] = "Negras"
    game.headers["Result"] = board.result(claim_draw=True)
    if headers:  # partida importada: conserva jugadores, evento y resultado (p. ej. abandono)
        for k, v in headers.items():
            if k not in ("FEN", "SetUp", "Round") and v and v != "?":
                game.headers[k] = v
    path = folder / "partida.pgn"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(str(game), encoding="utf-8")
    tmp.replace(path)  # escritura atómica
    return path


def list_games(base: Path | None = None) -> list[SavedGame]:
    base = base or GAMES_DIR
    out = []
    if not base.exists():
        return out
    for folder in sorted(base.iterdir(), reverse=True):
        pgn = folder / "partida.pgn"
        if not pgn.exists():
            continue
        try:
            with pgn.open(encoding="utf-8") as fh:
                game = chess.pgn.read_game(fh)
            n = len(list(game.mainline_moves()))
        except Exception:
            continue
        w, b = game.headers.get("White", ""), game.headers.get("Black", "")
        players = "" if (w, b) in (("Blancas", "Negras"), ("?", "?"), ("", "")) else f"{w} vs {b}"
        out.append(SavedGame(folder.name, folder, n, game.headers.get("Result", "*"), game.board().fen(), players))
    return out
