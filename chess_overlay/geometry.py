"""Geometría del tablero en pantalla: región, orientación y mapeo casilla <-> píxel."""
from __future__ import annotations

from dataclasses import asdict, dataclass

import chess


@dataclass(frozen=True)
class BoardGeometry:
    """Rectángulo del tablero en píxeles físicos de pantalla.

    `flipped=True` significa que las negras están abajo (juegas con negras).
    """

    x: int
    y: int
    size: int
    flipped: bool = False

    @property
    def square_size(self) -> float:
        return self.size / 8.0

    def cell(self, square: chess.Square) -> tuple[int, int]:
        """(columna, fila) visual de una casilla, con (0, 0) arriba a la izquierda."""
        file, rank = chess.square_file(square), chess.square_rank(square)
        if self.flipped:
            return 7 - file, rank
        return file, 7 - rank

    def square_at_cell(self, col: int, row: int) -> chess.Square:
        if self.flipped:
            return chess.square(7 - col, row)
        return chess.square(col, 7 - row)

    def square_rect_local(self, square: chess.Square) -> tuple[int, int, int, int]:
        """(x0, y0, x1, y1) relativo a la esquina del tablero."""
        col, row = self.cell(square)
        s = self.square_size
        return round(col * s), round(row * s), round((col + 1) * s), round((row + 1) * s)

    def square_center_local(self, square: chess.Square) -> tuple[float, float]:
        col, row = self.cell(square)
        s = self.square_size
        return (col + 0.5) * s, (row + 0.5) * s

    def with_flipped(self, flipped: bool) -> "BoardGeometry":
        return BoardGeometry(self.x, self.y, self.size, flipped)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "BoardGeometry":
        return cls(int(d["x"]), int(d["y"]), int(d["size"]), bool(d.get("flipped", False)))
