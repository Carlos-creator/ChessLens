"""Categorías de jugada (las de Game Review de Chess.com, incluida la nueva 'Engañosa')."""
from __future__ import annotations

from enum import Enum


class MoveClass(str, Enum):
    BRILLIANT = "brilliant"
    GREAT = "great"
    BEST = "best"
    EXCELLENT = "excellent"
    GOOD = "good"
    BOOK = "book"
    FORCED = "forced"
    TRICKY = "tricky"
    INACCURACY = "inaccuracy"
    MISTAKE = "mistake"
    MISS = "miss"
    BLUNDER = "blunder"

    @property
    def label(self) -> str:
        return META[self][0]

    @property
    def symbol(self) -> str:
        return META[self][1]

    @property
    def color(self) -> str:
        return META[self][2]

    @property
    def nag(self) -> int | None:
        return META[self][3]


# nombre en español, símbolo del ícono, color (hex), NAG de PGN
META: dict[MoveClass, tuple[str, str, str, int | None]] = {
    MoveClass.BRILLIANT: ("Brillante", "!!", "#1BACA6", 3),
    MoveClass.GREAT: ("Genial", "!", "#5B8BB0", 1),
    MoveClass.BEST: ("Mejor", "★", "#22A247", None),
    MoveClass.EXCELLENT: ("Excelente", "👍", "#5CB338", None),
    MoveClass.GOOD: ("Buena", "✓", "#77915F", None),
    MoveClass.BOOK: ("Libro", "📖", "#A88865", None),
    MoveClass.FORCED: ("Forzada", "→", "#6E8E78", None),
    MoveClass.TRICKY: ("Engañosa", "!?", "#8E44AD", 5),
    MoveClass.INACCURACY: ("Imprecisión", "?!", "#F7C631", 6),
    MoveClass.MISTAKE: ("Error", "?", "#FF8F1C", 2),
    MoveClass.MISS: ("Omisión", "✕", "#FF6B8A", 2),
    MoveClass.BLUNDER: ("Error grave", "??", "#E3342F", 4),
}

# Orden en el que se muestran en el resumen (de mejor a peor, como en la imagen de referencia).
DISPLAY_ORDER = [
    MoveClass.BRILLIANT, MoveClass.GREAT, MoveClass.BEST, MoveClass.EXCELLENT, MoveClass.GOOD,
    MoveClass.TRICKY, MoveClass.BOOK, MoveClass.FORCED, MoveClass.INACCURACY, MoveClass.MISTAKE,
    MoveClass.MISS, MoveClass.BLUNDER,
]

# Umbrales de puntos esperados perdidos (support.chess.com, Classification V2).
EP_THRESHOLDS = [
    (0.02, MoveClass.EXCELLENT),
    (0.05, MoveClass.GOOD),
    (0.10, MoveClass.INACCURACY),
    (0.20, MoveClass.MISTAKE),
    (1.01, MoveClass.BLUNDER),
]
