"""Detección automática del tablero en una captura de pantalla.

Estrategia (rápida y sin red neuronal, suficiente para Lichess/Chess.com/GUI local):
1. Bordes Canny -> contornos -> candidatos cuadrados grandes.
2. Cada candidato se valida con un patrón de ajedrez: las casillas vacías alternan
   claro/oscuro, así que el color de fondo de (i, j) se parece al de (i+1, j+1) y difiere
   del de (i, j+1).
3. Si nada pasa la validación, se cae a un barrido por proyecciones de gradiente.

Si falla en tu tema, usa `--region x,y,size` en la calibración.
"""
from __future__ import annotations

import cv2
import numpy as np


def _cell_bg_colors(board: np.ndarray) -> np.ndarray:
    """Color de fondo (mediana del borde interno) de cada una de las 64 celdas -> (8, 8, 3)."""
    h, w = board.shape[:2]
    out = np.zeros((8, 8, 3), np.float32)
    for r in range(8):
        for c in range(8):
            cell = board[r * h // 8:(r + 1) * h // 8, c * w // 8:(c + 1) * w // 8]
            k = max(2, cell.shape[0] // 10)
            ring = np.concatenate([
                cell[:k].reshape(-1, 3), cell[-k:].reshape(-1, 3),
                cell[:, :k].reshape(-1, 3), cell[:, -k:].reshape(-1, 3),
            ])
            out[r, c] = np.median(ring, axis=0)
    return out


def checker_score(board: np.ndarray) -> float:
    """>0 si la región parece un tablero 8x8. Mayor es mejor."""
    if board.shape[0] < 80:
        return -1.0
    bg = _cell_bg_colors(board)
    parity = (np.indices((8, 8)).sum(axis=0) % 2).astype(bool)
    a, b = bg[~parity], bg[parity]
    ca, cb = np.median(a, axis=0), np.median(b, axis=0)
    contrast = float(np.linalg.norm(ca - cb))
    if contrast < 15:
        return -1.0
    # Fracción de celdas cuyo fondo está más cerca del color de su paridad.
    da_ok = np.linalg.norm(a - ca, axis=1) < np.linalg.norm(a - cb, axis=1)
    db_ok = np.linalg.norm(b - cb, axis=1) < np.linalg.norm(b - ca, axis=1)
    consistency = (da_ok.sum() + db_ok.sum()) / 64.0
    if consistency < 0.85:
        return -1.0
    return consistency * min(contrast, 120) / 120


def _refine(img: np.ndarray, x: int, y: int, size: int, r: int = 10) -> tuple[int, int, int]:
    """Ajuste fino alineando las 7 líneas internas de la cuadrícula con los bordes fuertes.

    Entre una casilla clara y una oscura hay un salto de color; si (x, size) es correcto,
    las posiciones x + k*size/8 (k=1..7) caen justo sobre esos saltos.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    gx = np.abs(np.diff(gray, axis=1))
    gy = np.abs(np.diff(gray, axis=0))
    H, W = gray.shape
    y0, y1 = max(0, y), min(H, y + size)
    x0, x1 = max(0, x), min(W - 1, x + size)
    col = np.zeros(W)
    col[:W - 1] = gx[y0:y1].mean(axis=0)
    row = np.zeros(H)
    row[:H - 1] = gy[:, x0:x1].mean(axis=1)

    def line_energy(profile: np.ndarray, start: float, s: float) -> float:
        # El salto entre píxel p-1 y p queda en diff[p-1].
        idx = np.round(start + np.arange(1, 8) * s / 8).astype(int) - 1
        if idx.min() < 0 or idx.max() >= len(profile):
            return -1.0
        return float(profile[idx].sum())

    best = (-1.0, x, y, size)
    for ds in range(-2 * r, 2 * r + 1):
        s = size + ds
        if s < 64:
            continue
        bx = max(((line_energy(col, x + dx, s), x + dx) for dx in range(-r, r + 1)))
        by = max(((line_energy(row, y + dy, s), y + dy) for dy in range(-r, r + 1)))
        total = bx[0] + by[0]
        if total > best[0]:
            best = (total, bx[1], by[1], s)
    _, bx, by, bs = best
    return bx, by, bs


def locate_board(img_bgr: np.ndarray, min_size: int = 160) -> tuple[int, int, int] | None:
    """Devuelve (x, y, size) del tablero dentro de la imagen, o None."""
    gray = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 20, 60)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)

    candidates: list[tuple[int, int, int]] = []
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if w < min_size or h < min_size:
            continue
        if abs(w - h) > 0.06 * max(w, h):
            continue
        candidates.append((x, y, min(w, h)))
    # Además de cada rectángulo, prueba una versión con 1-2 px menos (el borde dilatado).
    scored = []
    seen = set()
    for x, y, s in sorted(candidates, key=lambda c: -c[2])[:40]:
        for inset in (0, 1, 2):
            key = (x + inset, y + inset, s - 2 * inset)
            if key in seen:
                continue
            seen.add(key)
            sc = checker_score(img_bgr[key[1]:key[1] + key[2], key[0]:key[0] + key[2]])
            if sc > 0:
                scored.append((sc * (key[2] ** 0.25), key))
    if not scored:
        return None
    _, (x, y, s) = max(scored)
    return _refine(img_bgr, x, y, s)


def locate_by_colors(img_bgr: np.ndarray, light: np.ndarray, dark: np.ndarray, tol: float = 30.0
                     ) -> tuple[int, int, int] | None:
    """Busca el tablero en una pantalla completa por el color de sus casillas (aprendido al
    calibrar). Sirve para volver a encontrarlo en plena partida aunque ocupe poco espacio o
    haya otras cosas en pantalla. Devuelve (x, y, lado) o None."""
    k = 4
    small = img_bgr[::k, ::k].astype(np.float32)
    mask = (np.linalg.norm(small - np.asarray(light, np.float32), axis=2) < tol) | \
           (np.linalg.norm(small - np.asarray(dark, np.float32), axis=2) < tol)

    def run(p: np.ndarray):
        if p.max() < 8:
            return None
        on = p >= p.max() * 0.3
        best, start = None, None
        for i, v in enumerate(list(on) + [False]):
            if v and start is None:
                start = i
            if not v and start is not None:
                if best is None or i - start > best[1] - best[0]:
                    best = (start, i)
                start = None
        return best

    xr, yr = run(mask.sum(axis=0)), run(mask.sum(axis=1))
    if xr is None or yr is None:
        return None
    side = max(xr[1] - xr[0], yr[1] - yr[0])
    if side < 24 or abs((xr[1] - xr[0]) - (yr[1] - yr[0])) > side / 5:
        return None
    m = k * 6
    x0, y0 = max(0, xr[0] * k - m), max(0, yr[0] * k - m)
    crop = img_bgr[y0:y0 + side * k + 2 * m, x0:x0 + side * k + 2 * m]
    fine = locate_board(crop, min_size=int(side * k * 0.8))
    if fine is not None:
        return x0 + fine[0], y0 + fine[1], fine[2]
    x, y, s = xr[0] * k, yr[0] * k, side * k
    return (x, y, s) if checker_score(img_bgr[y:y + s, x:x + s]) > 0 else None
