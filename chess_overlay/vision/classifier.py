"""Clasificación de las 64 casillas por plantillas calibradas.

Idea: en la posición inicial sabemos qué hay en cada casilla, así que de una sola
captura sacamos plantillas de las 12 piezas y de la casilla vacía para EL TEMA QUE
ESTÁS USANDO (colores del tablero y set de piezas). Es robusto, explicable y no requiere
entrenar nada en la semana 1.

Para que la misma pieza se reconozca sobre casilla clara, oscura o resaltada (última
jugada), cada recorte se normaliza: se estima el color de fondo con el anillo exterior
y los píxeles de fondo se reemplazan por un gris neutro. Solo queda la "silueta" de la
pieza con su brillo (blancas claras, negras oscuras).

Semana 3+: este módulo se puede reemplazar por una CNN pequeña exportada a ONNX
(misma firma `classify(board_img) -> list[str]`), útil también para Android.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import chess
import cv2
import numpy as np

from ..geometry import BoardGeometry

PATCH = 40  # lado del recorte normalizado
EMPTY = "."
LABELS = [EMPTY] + list("PNBRQKpnbrqk")


def _crop_cells(board_img: np.ndarray) -> list[np.ndarray]:
    """Recorta las 64 celdas en orden visual (fila 0 = arriba)."""
    h, w = board_img.shape[:2]
    cells = []
    for r in range(8):
        for c in range(8):
            y0, y1 = r * h // 8, (r + 1) * h // 8
            x0, x1 = c * w // 8, (c + 1) * w // 8
            cells.append(board_img[y0:y1, x0:x1])
    return cells


def cell_background(cell: np.ndarray) -> np.ndarray:
    """Color de fondo de una celda (mediana del anillo exterior), BGR float."""
    k = max(2, cell.shape[0] // 12)
    ring = np.concatenate([
        cell[:k].reshape(-1, 3), cell[-k:].reshape(-1, 3),
        cell[:, :k].reshape(-1, 3), cell[:, -k:].reshape(-1, 3),
    ])
    return np.median(ring, axis=0).astype(np.float32)


def normalize_cell(cell: np.ndarray) -> tuple[np.ndarray, float]:
    """-> (vector normalizado PATCH*PATCH float32, fracción de píxeles de pieza)."""
    cell = cv2.resize(cell, (PATCH, PATCH), interpolation=cv2.INTER_AREA).astype(np.float32)
    k = 3
    ring = np.concatenate([
        cell[:k].reshape(-1, 3), cell[-k:].reshape(-1, 3),
        cell[:, :k].reshape(-1, 3), cell[:, -k:].reshape(-1, 3),
    ])
    bg = np.median(ring, axis=0)
    dist = np.linalg.norm(cell - bg, axis=2)
    fg = dist > 38
    # Ignora el borde exterior (coordenadas a-h/1-8 que algunos sitios dibujan en las esquinas).
    fg[:4, :] = fg[-4:, :] = False
    fg[:, :4] = fg[:, -4:] = False
    fg = cv2.morphologyEx(fg.astype(np.uint8), cv2.MORPH_OPEN, np.ones((2, 2), np.uint8)).astype(bool)
    gray = cv2.cvtColor(cell.astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32)
    out = np.where(fg, gray, 128.0)
    return out.reshape(-1), float(fg.mean())


def _is_marker(vec: np.ndarray) -> bool:
    """Puntito o círculo de "jugada posible" (Lichess, Chess.com): una sola mancha redonda,
    pequeña y de un solo tono. Una pieza tiene contorno y relleno de tonos distintos."""
    fg = (vec != 128.0).reshape(PATCH, PATCH).astype(np.uint8)
    frac = fg.mean()
    if frac == 0 or frac > 0.2:
        return False
    n, lab, st, _ = cv2.connectedComponentsWithStats(fg)
    if n != 2:
        return False
    cnts, _ = cv2.findContours(fg, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    _, r = cv2.minEnclosingCircle(cnts[0])
    roundness = fg.sum() / (np.pi * r * r + 1e-6)
    return roundness > 0.8 and float(vec[vec != 128.0].std()) < 30


def _is_light(sq: chess.Square) -> bool:
    return (chess.square_file(sq) + chess.square_rank(sq)) % 2 == 1


@dataclass
class ClassifiedBoard:
    labels: list[str]          # 64 etiquetas en orden de casilla python-chess (a1=0 ... h8=63)
    confidence: list[float]    # 0..1 por casilla
    highlighted: list[int] = field(default_factory=list)  # casillas con fondo resaltado

    def placement_fen(self) -> str:
        board = chess.Board(None)
        for sq, lab in enumerate(self.labels):
            if lab != EMPTY:
                board.set_piece_at(sq, chess.Piece.from_symbol(lab))
        return board.board_fen()

    @property
    def min_confidence(self) -> float:
        return min(self.confidence)

    def last_mover(self) -> chess.Color | None:
        """Color de quien hizo la última jugada, según el resaltado de la plataforma.

        Casi todas las plataformas pintan origen y destino de la última jugada. La casilla
        resaltada que tiene pieza es el destino, y esa pieza es de quien acaba de mover.
        """
        if not 1 <= len(self.highlighted) <= 3:
            return None
        colors = {self.labels[sq].isupper() for sq in self.highlighted if self.labels[sq] != EMPTY}
        if len(colors) != 1:
            return None
        return chess.WHITE if colors.pop() else chess.BLACK


class TemplateClassifier:
    def __init__(self, templates: np.ndarray, template_labels: list[str], empty_fg: float,
                 bg_light: np.ndarray | None = None, bg_dark: np.ndarray | None = None):
        templates = templates.astype(np.float32)
        # Descarta plantillas incoherentes: si al calibrar ya se había movido una pieza
        # (Lichess, partida empezada), esa casilla dice "peón" pero está vacía, o al revés.
        fgs = (templates != 128.0).mean(axis=1)
        keep = [i for i, lab in enumerate(template_labels)
                if (lab == EMPTY and fgs[i] <= 0.12) or (lab != EMPTY and fgs[i] >= 0.08)]
        self.dropped = len(template_labels) - len(keep)
        if keep and self.dropped:
            templates = templates[keep]
            template_labels = [template_labels[i] for i in keep]
            empties = [float(fgs[i]) for i in keep if template_labels[keep.index(i)] == EMPTY]
            empty_fg = float(np.percentile(empties, 95)) if empties else 0.02
        self.templates = templates
        self.template_labels = template_labels
        self.empty_fg = empty_fg
        self.bg_light = bg_light
        self.bg_dark = bg_dark
        # Fracción de "pieza" de la pieza más pequeña (el peón). Los puntitos de jugadas
        # posibles y los marcadores son mucho más chicos: por debajo de la mitad, vacía.
        piece_fg = [float((t != 128.0).mean()) for t, lab in zip(self.templates, template_labels) if lab != EMPTY]
        self.min_piece_fg = min(piece_fg) if piece_fg else 0.2

    # --- calibración -----------------------------------------------------------
    @classmethod
    def calibrate(cls, board_img: np.ndarray, flipped: bool,
                  reference: chess.Board | None = None) -> "TemplateClassifier":
        """Crea plantillas a partir de una captura de una posición conocida (inicial por defecto)."""
        reference = reference or chess.Board()
        geo = BoardGeometry(0, 0, board_img.shape[0], flipped)
        vecs, labels, empty_fgs = [], [], []
        light, dark = [], []
        for idx, cell in enumerate(_crop_cells(board_img)):
            sq = geo.square_at_cell(idx % 8, idx // 8)
            piece = reference.piece_at(sq)
            vec, fg = normalize_cell(cell)
            vecs.append(vec)
            labels.append(piece.symbol() if piece else EMPTY)
            (light if _is_light(sq) else dark).append(cell_background(cell))
            if not piece:
                empty_fgs.append(fg)
        empty_fg = float(np.percentile(empty_fgs, 95)) if empty_fgs else 0.02
        return cls(np.stack(vecs), labels, empty_fg, np.median(light, axis=0), np.median(dark, axis=0))

    @staticmethod
    def detect_flipped(board_img: np.ndarray) -> bool:
        """En la posición inicial, ¿están las negras abajo? Compara el brillo de las piezas."""
        cells = _crop_cells(board_img)

        def piece_brightness(rows: range) -> float:
            vals = []
            for r in rows:
                for c in range(8):
                    vec, fg = normalize_cell(cells[r * 8 + c])
                    mask = vec != 128.0
                    if mask.any():
                        # Media (no mediana): los contornos oscuros de las piezas blancas
                        # pueden ser más de la mitad de los píxeles en algunos sets.
                        vals.append(float(np.mean(vec[mask])))
            return float(np.mean(vals)) if vals else 0.0

        return piece_brightness(range(0, 2)) > piece_brightness(range(6, 8))

    # --- inferencia -------------------------------------------------------------
    def classify(self, board_img: np.ndarray, flipped: bool) -> ClassifiedBoard:
        geo = BoardGeometry(0, 0, board_img.shape[0], flipped)
        labels = [EMPTY] * 64
        conf = [1.0] * 64
        highlighted: list[int] = []
        vecs, fgs, squares = [], [], []
        for idx, cell in enumerate(_crop_cells(board_img)):
            sq = geo.square_at_cell(idx % 8, idx // 8)
            vec, fg = normalize_cell(cell)
            vecs.append(vec)
            fgs.append(fg)
            squares.append(sq)
            if self.bg_light is not None:
                expected = self.bg_light if _is_light(sq) else self.bg_dark
                if np.linalg.norm(cell_background(cell) - expected) > 28:
                    highlighted.append(sq)
        X = np.stack(vecs)
        # Distancia media absoluta a cada plantilla (64 x N).
        d = np.abs(X[:, None, :] - self.templates[None, :, :]).mean(axis=2)
        tl = np.array(self.template_labels)
        empty_limit = max(self.empty_fg * 1.5, 0.45 * self.min_piece_fg, 0.06)
        for i, sq in enumerate(squares):
            if fgs[i] <= empty_limit or _is_marker(vecs[i]):
                labels[sq] = EMPTY
                continue
            order = np.argsort(d[i])
            best = tl[order[0]]
            labels[sq] = str(best)
            other = next((j for j in order[1:] if tl[j] != best), None)
            if other is not None:
                d1, d2 = d[i, order[0]], d[i, other]
                conf[sq] = float(np.clip((d2 - d1) / (d2 + 1e-6), 0, 1))
        return ClassifiedBoard(labels, conf, highlighted)

    # --- piezas que faltan -----------------------------------------------------------
    def missing(self) -> set[str]:
        """Tipos de pieza sin plantilla. Pasa al calibrar a mitad de partida: si no hay caballos
        en el tablero, la app no sabe cómo se ven y un caballo se lee como torre o alfil."""
        return set("PNBRQKpnbrqk") - set(self.template_labels)

    def same_theme(self, other: "TemplateClassifier", tol: float = 30.0) -> bool:
        if self.bg_light is None or other.bg_light is None:
            return False
        return (np.linalg.norm(np.asarray(self.bg_light) - np.asarray(other.bg_light)) < tol and
                np.linalg.norm(np.asarray(self.bg_dark) - np.asarray(other.bg_dark)) < tol)

    # --- persistencia ------------------------------------------------------------
    def save(self, path: Path) -> None:
        extra = {}
        if self.bg_light is not None:
            extra = {"bg_light": self.bg_light, "bg_dark": self.bg_dark}
        np.savez_compressed(path, templates=self.templates, labels=np.array(self.template_labels),
                            empty_fg=np.array(self.empty_fg), **extra)

    @classmethod
    def load(cls, path: Path) -> "TemplateClassifier":
        data = np.load(path)
        light = data["bg_light"] if "bg_light" in data else None
        dark = data["bg_dark"] if "bg_dark" in data else None
        return cls(data["templates"], [str(x) for x in data["labels"]], float(data["empty_fg"]), light, dark)
