"""Libro de aperturas: usa un libro Polyglot (.bin) si existe en ./books/, y si no, un
repertorio mínimo incrustado con las aperturas más comunes (suficiente para la demo)."""
from __future__ import annotations

from pathlib import Path

import chess
import chess.polyglot

_LINES = """
e4 e5 Nf3 Nc6 Bb5 a6 Ba4 Nf6 O-O Be7 Re1 b5 Bb3 d6 c3 O-O
e4 e5 Nf3 Nc6 Bc4 Bc5 c3 Nf6 d4 exd4 cxd4 Bb4+
e4 e5 Nf3 Nc6 Bc4 Nf6 d3 Be7 O-O O-O
e4 e5 Nf3 Nc6 d4 exd4 Nxd4 Nf6 Nxc6 bxc6
e4 e5 Nf3 Nf6 Nxe5 d6 Nf3 Nxe4 d4 d5
e4 e5 Nf3 d6 d4 Nf6 Nc3 Nbd7
e4 c5 Nf3 d6 d4 cxd4 Nxd4 Nf6 Nc3 a6 Be3 e5
e4 c5 Nf3 Nc6 d4 cxd4 Nxd4 Nf6 Nc3 e5 Ndb5 d6
e4 c5 Nf3 e6 d4 cxd4 Nxd4 Nc6 Nc3 Qc7
e4 c5 Nc3 Nc6 g3 g6 Bg2 Bg7
e4 e6 d4 d5 Nc3 Nf6 Bg5 Be7 e5 Nfd7
e4 e6 d4 d5 e5 c5 c3 Nc6 Nf3 Qb6
e4 c6 d4 d5 Nc3 dxe4 Nxe4 Bf5 Ng3 Bg6
e4 c6 d4 d5 e5 Bf5 Nf3 e6
e4 d5 exd5 Qxd5 Nc3 Qa5 d4 Nf6
e4 d6 d4 Nf6 Nc3 g6 f4 Bg7
e4 Nf6 e5 Nd5 d4 d6 Nf3 g6
d4 d5 c4 e6 Nc3 Nf6 Bg5 Be7 e3 O-O Nf3 Nbd7
d4 d5 c4 c6 Nf3 Nf6 Nc3 dxc4 a4 Bf5
d4 d5 c4 dxc4 Nf3 Nf6 e3 e6 Bxc4 c5
d4 d5 Bf4 Nf6 e3 e6 Nf3 c5 c3 Nc6
d4 d5 Nf3 Nf6 e3 e6 Bd3 c5 c3 Nc6
d4 Nf6 c4 e6 Nc3 Bb4 e3 O-O Bd3 d5
d4 Nf6 c4 e6 Nf3 b6 g3 Ba6
d4 Nf6 c4 g6 Nc3 Bg7 e4 d6 Nf3 O-O Be2 e5
d4 Nf6 c4 g6 Nc3 d5 cxd5 Nxd5 e4 Nxc3 bxc3 Bg7
d4 Nf6 c4 c5 d5 e6 Nc3 exd5 cxd5 d6
d4 Nf6 Bf4 g6 e3 Bg7 Nf3 O-O
d4 f5 g3 Nf6 Bg2 g6 Nf3 Bg7
c4 e5 Nc3 Nf6 Nf3 Nc6 g3 d5
c4 Nf6 Nc3 e5 Nf3 Nc6 g3 Bb4
Nf3 d5 g3 Nf6 Bg2 c6 O-O Bg4
Nf3 Nf6 c4 g6 Nc3 Bg7 e4 d6
"""


class OpeningBook:
    def __init__(self, polyglot_path: Path | None = None, max_ply: int = 24):
        self.max_ply = max_ply
        self._reader = None
        if polyglot_path is None:
            books = sorted((Path(__file__).resolve().parents[2] / "books").glob("*.bin"))
            polyglot_path = books[0] if books else None
        if polyglot_path and Path(polyglot_path).exists():
            self._reader = chess.polyglot.open_reader(str(polyglot_path))
        self._known: set[tuple[int, str]] = set()
        for line in _LINES.strip().splitlines():
            b = chess.Board()
            for san in line.split():
                mv = b.parse_san(san)
                self._known.add((chess.polyglot.zobrist_hash(b), mv.uci()))
                b.push(mv)

    def is_book(self, board: chess.Board, move: chess.Move) -> bool:
        if board.ply() >= self.max_ply:
            return False
        if self._reader is not None:
            try:
                if any(e.move == move for e in self._reader.find_all(board)):
                    return True
            except IndexError:
                pass
        return (chess.polyglot.zobrist_hash(board), move.uci()) in self._known
