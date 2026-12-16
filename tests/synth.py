"""Renderizador sintético de tableros para probar la visión sin navegador."""
from __future__ import annotations

import os
import random

import chess
import numpy as np
from PIL import Image, ImageDraw, ImageFont

GLYPH = {chess.PAWN: "♟", chess.KNIGHT: "♞", chess.BISHOP: "♝", chess.ROOK: "♜", chess.QUEEN: "♛", chess.KING: "♚"}
THEMES = {
    "lichess": ((240, 217, 181), (181, 136, 99)),
    "chesscom": ((235, 236, 208), (115, 149, 82)),
    "blue": ((222, 227, 230), (140, 162, 173)),
}
FONT_PATH = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "seguisym.ttf")


def font_available() -> bool:
    return os.path.exists(FONT_PATH)


def render_board(board: chess.Board, sq: int = 64, theme: str = "lichess", flipped: bool = False,
                 highlight: tuple[int, int] | None = None, coords: bool = True,
                 dots: list[int] | None = None, drag: tuple[int, tuple[int, int]] | None = None) -> np.ndarray:
    """`dots`: casillas con el puntito de "jugada posible" (como Chess.com/Lichess).
    `drag`: (casilla origen, (dx, dy)) pieza a medio arrastrar desplazada en píxeles.
    Devuelve imagen BGR (8*sq x 8*sq)."""
    light, dark = THEMES[theme]
    img = Image.new("RGB", (8 * sq, 8 * sq))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT_PATH, int(sq * 0.78))
    small = ImageFont.truetype(FONT_PATH, max(8, sq // 6))
    for s in chess.SQUARES:
        f, r = chess.square_file(s), chess.square_rank(s)
        col, row = (7 - f, r) if flipped else (f, 7 - r)
        color = light if (f + r) % 2 else dark
        if highlight and s in highlight:
            color = (205, 210, 106) if (f + r) % 2 else (170, 162, 58)
        x0, y0 = col * sq, row * sq
        d.rectangle([x0, y0, x0 + sq - 1, y0 + sq - 1], fill=color)
        if coords and col == 0:
            d.text((x0 + 2, y0 + 1), "12345678"[r], font=small, fill=dark if color == light else light)
        if coords and row == 7:
            d.text((x0 + sq - sq // 6, y0 + sq - sq // 5), "abcdefgh"[f], font=small,
                   fill=dark if color == light else light)
        if dots and s in dots and not board.piece_at(s):
            r0 = sq * 0.16
            d.ellipse([x0 + sq / 2 - r0, y0 + sq / 2 - r0, x0 + sq / 2 + r0, y0 + sq / 2 + r0], fill=(100, 110, 90))
        p = board.piece_at(s)
        if drag and s == drag[0]:
            p_drag, (dx, dy) = p, drag[1]
            p = None
            dx0, dy0 = x0 + dx, y0 + dy
        if p:
            fill = (250, 250, 250) if p.color else (30, 30, 30)
            stroke = (30, 30, 30) if p.color else (200, 200, 200)
            d.text((x0 + sq / 2, y0 + sq / 2 + sq * 0.04), GLYPH[p.piece_type], font=font, fill=fill,
                   anchor="mm", stroke_width=max(1, sq // 32), stroke_fill=stroke)
    if drag:
        fill = (250, 250, 250) if p_drag.color else (30, 30, 30)
        stroke = (30, 30, 30) if p_drag.color else (200, 200, 200)
        d.text((dx0 + sq / 2, dy0 + sq / 2), GLYPH[p_drag.piece_type], font=font, fill=fill, anchor="mm",
               stroke_width=max(1, sq // 32), stroke_fill=stroke)
    return np.asarray(img)[:, :, ::-1].copy()


def render_screen(board_img: np.ndarray, offset=(137, 91), size=(1280, 800), seed: int = 0) -> np.ndarray:
    """Pega el tablero en una "pantalla" falsa con ruido de interfaz alrededor."""
    rng = np.random.default_rng(seed)
    screen = np.full((size[1], size[0], 3), (40, 38, 36), np.uint8)
    for _ in range(25):  # rectángulos de UI
        x, y = rng.integers(0, size[0] - 50), rng.integers(0, size[1] - 30)
        w, h = rng.integers(20, 200), rng.integers(10, 60)
        screen[y:y + h, x:x + w] = rng.integers(30, 200, 3)
    x, y = offset
    h, w = board_img.shape[:2]
    screen[y - 6:y + h + 6, x - 6:x + w + 6] = (60, 60, 60)
    screen[y:y + h, x:x + w] = board_img
    return screen


def random_position(plies: int, seed: int) -> tuple[chess.Board, chess.Move | None]:
    rnd = random.Random(seed)
    b = chess.Board()
    last = None
    for _ in range(plies):
        moves = list(b.legal_moves)
        if not moves:
            break
        caps = [m for m in moves if b.is_capture(m)]
        last = rnd.choice(caps if caps and rnd.random() < 0.5 else moves)
        b.push(last)
    return b, last
